"""Save Editor: players' records in an Xbox dynasty save (data.dat) changed, with the game closed.

  open_save(folder)                     an Editor on the save in that folder (its signature checked)
  Editor.find(text)                     [(key, name)] of the players whose names have the text in them
  Editor.pitches(key)                   his pitching ratings, as League News reads them, or None for a hitter
  Editor.set_pitch(key, slot, kind, movement, control, velocity)
                                        one of pitches 2-5 (slot 0-3) set: its type (editor05.PITCHES), its movement
                                        (0-15, as the record keeps it) and its control and velocity (0-100)
  Editor.restore_pitches(key, other)    his pitches 2-5 as another save of the dynasty has them (an earlier one:
                                        Tim Wakefield's knuckleball, which the game took from him in the 2008 spring)
  Editor.retired(other)                 [(key, name)] of the players in another (earlier) save of the dynasty who are
                                        gone from this one: retired, their keys given to new players
  Editor.unretire(other, key)           one of them brought back as a free agent: his records from the other save over
                                        a spare unsigned free agent's (the game recycles those too); (his key now,
                                        the name of the player he replaced)
  Editor.contract(key) / set_contract(key, pay, years)
                                        his contract: pay a year in dollars ($100,000 steps, $100,000 to $25.6M) and
                                        the years left (this season counts, 1-5); a player on a roster only
  Editor.ratings(key) / set_ratings(key, **values)
                                        his hitting ratings (contact and power against left- and right-handers, 0-100),
                                        speed (0-100) and fielding and running ratings (0-100 as the game shows them)
  Editor.positions(key) / set_positions(key, primary, secondary)
                                        his position and his secondary one, as the codes PRIMARY and SECONDARY name;
                                        a hitter stays a hitter and a pitcher a pitcher (a starter or a reliever)
  Editor.info(key) / set_info(key, number, bats, throws, height, weight, born)
                                        his uniform number, bats (0 R, 1 L, 2 S), throws (0 R, 1 L), height in
                                        inches, weight in pounds and birth date (a datetime.date)
  Editor.injury(key) / set_injury_days(key, days)
                                        his injury, (kind, days left) or None, and the days left changed; heal(key)
                                        clears it (he stays on his club's disabled list until it activates him, as
                                        after any injury)
  Editor.roster(club) / trade(club_a, keys_a, club_b, keys_b)
                                        a big-league club's 25 (club: 0-29, the franchises' order), and a trade between
                                        two of them, up to three players a side: hitters for hitters and pitchers for
                                        pitchers in equal numbers, each taking the other's roster slot
  Editor.export_csv(path, club) / import_csv(path)
                                        every player's ratings (and a pitcher's stamina and fastball) to a CSV file,
                                        and a CSV like it back: the rows that differ, matched by key (or by name)
  Editor.lineups(club) / set_lineup(club, which, order) / set_roles(club, roles) / next_starter(club) /
                                        set_next_starter(club, slot)
                                        a club's four lineups (vs right- and left-handers, with and without the DH:
                                        LINEUPS) as [(key, position)] in batting order, and its pitching staff
                                        (ROLES: starters, long, middle, setup, closer) as {role: [keys]}
  Editor.details(key) / set_details(key, **values)
                                        the rest of what the game keeps on him (DETAILS): plate discipline, bunting,
                                        star power, top prospect; his tendencies and spray chart against each hand;
                                        a pitcher's pickoff move and delivery; his look
  Editor.set_pitching(key, stamina, control, velocity)
                                        a pitcher's stamina and his fastball's control and velocity (0-100)
  Editor.write(root, why)               the changed save signed and written, backed up first (Saves > Backups); the
                                        edits noted in League News' ledger, so it doesn't report them as the game's

Where it is (FORMAT_NOTES.md, "Pitch types and movement"): the 20-byte pitching records after the 1800-entry stats
key list in tagged region 16-17, by that list's row. Pitches 2-5 are 25 bits each from bit 64 (movement 4 bits,
its break's direction 3 at +4, control at +7, velocity at +14), each pitch's type in the four bits at 59, 85, 110 and 135.
"""
import datetime
import io
import os
import collections
import struct

import news05 as N
import saves05 as S

PITCHES = {1: "changeup", 2: "curveball", 3: "knuckleball", 4: "screwball", 5: "sinker", 6: "slider", 7: "splitter",
           8: "two-seam fastball", 9: "cutter", 10: "circle change", 11: "forkball", 12: "knuckle curve",
           13: "palmball", 14: "slurve"}
SLOTS = ((64, 59), (89, 85), (114, 110), (139, 135))  # (each pitch's first bit, its type's)
# the way a pitch breaks (the database's "description", 3 bits over its movement; no screen shows it). The game makes it
# an angle (0x7BD99): 1-7 are 300 down to 60 degrees by 40s, and its flight (0x78280) goes up by the angle's cosine and
# to the side by its sine, times the movement: 4 is straight down, 5-7 more toward a right-hander's glove side, 3-1
# toward his arm side (a left-hander's the other way round), and 0 straight up, which no real pitch but a fastball has
# (a knuckleball's isn't used). It goes with the type. What most right-handers' are, by type:
BREAKS = {1: 4, 2: 4, 3: 4, 4: 3, 5: 4, 6: 6, 7: 4, 8: 3, 9: 7, 10: 6, 11: 4, 12: 4, 13: 4, 14: 6}
# the types no pitcher of the game's has with 0 (its made-up rookies have it for 10 and up: 0x449700 only knows 1-9, a
# slip of EA's). set_pitch left 0 on every pitch it saved before Beta 4.2: that's how settle_breaks knows whose to put
# back
BREAK_NEVER_0 = (2, 3, 4, 5, 6, 7, 8, 9)
# the ways to pick from, by which side of the plate from the pitcher's own arm, so they read the same for either hand
# (a left-hander's number is 8 less it). 0, straight up, isn't one to pick: settle_breaks would take it for a mistake
BREAK_NAMES = {4: "Down", 3: "Down, arm side", 2: "Arm side", 1: "Up, arm side", 5: "Down, glove side", 6: "Glove side",
               7: "Up, glove side", 0: "Up"}
TOP_FASTBALL = 101  # (Nolan Ryan's)
PITCH_BITS = (59, 160)  # (pitches 2-5, their types to the last velocity: what restore_pitches copies)
# the pitching table is a 4-byte head and then 1800 records of 20 bytes, five words each (the decomp's
# Unk80089894_PackD): its row's 20 bytes from the head on are the record before's last word, then the pitcher's words
# 0-3 (bit 32 on: stamina, fastball, pitches). His last word follows them: bits 167-173 counted from there are his
# current stamina (the hooks' field 27), never more than his stamina rating (every pitcher's equals it on Opening Day,
# none is over it in the season). The editor reads and writes those 24 bytes
CURRENT = 167
# a player's rows in the save's per-player tables (FORMAT_NOTES 3.3; mvp05/lib/tablesconv): the tagged tables 8-15 by
# his row in the 3250-entry key list (table 8 his 60-byte record), region 16's tables by it too (a 12-byte table, five
# 4-byte ones, a 16-byte one, each after a 4-byte head), and the 1800-row ones by his row in the 1800-entry key list
# (region 16's 20-byte pitching records, tables 18-24 his pitching stats)
T3250 = ((8, 60), (9, 16), (10, 16), (11, 4), (12, 12), (13, 12), (14, 4), (15, 12))
R16 = ((0, 12),) + tuple((39004 + 13004 * i, 4) for i in range(5)) + ((39004 + 5 * 13004, 16),)
T1800 = tuple((t, 12) for t in range(18, 25))
# what a player brought back keeps from the save he's copied from: his record (8), his hitting ratings (9, 10), his
# career hitting totals (region 16's 16-byte table: it grows in the season and over the winter, never zero), his
# pitching ratings and career pitching (table 24). His this-season and last-season lines stay the blank record's
# zeros: they'd be another year's (checked on 300 hitters from the 2008 Opening Day, deadline and 2009 spring saves:
# tables 14, 15 and region 16's 12-byte and 4-byte tables 2-4 are zero on Opening Day and grow in the season; 11, 12,
# 13 and the first 4-byte table change only over the winter)
KEEP = {("t", 8), ("t", 9), ("t", 10), ("r16", 39004 + 5 * 13004), ("pitch", 0), ("t", 24)}


# the ratings set_ratings changes: (name, where, what): "c"/"p" contact and power in the hitting records against left-
# (table 9) and right-handers (10), bits 0-6 and 7-13, 0-100; the rest player record fields: speed 0-100 as it is, the
# others 0-15, shown 0-50 by tens, then 55-100 by fives (FORMAT_NOTES, "Fielding / Running ratings")
RATINGS = (("contact_l", 9, 0), ("power_l", 9, 7), ("contact_r", 10, 0), ("power_r", 10, 7),
           ("speed", "f0D", 100), ("fielding", "f10", 15), ("range", "f11", 15), ("arm", "f0E", 15),
           ("accuracy", "f0F", 15), ("durability", "f12", 15), ("stealing", "f14", 15), ("baserunning", "f15", 15))
RATING_NAMES = dict(contact_l="Contact vs LHP", power_l="Power vs LHP", contact_r="Contact vs RHP",
                    power_r="Power vs RHP", speed="Speed", fielding="Fielding", range="Range",
                    arm="Throwing strength", accuracy="Throwing accuracy", durability="Durability",
                    stealing="Stealing aggressiveness", baserunning="Baserunning")
# his position and secondary position, the player info's two slots on the Edit Player screen: record fields f05 (bits
# 341-344) and the low four bits of f06 (345-348). Checked in the 2009 Opening Day save: Sweeney 1B/DH, Pujols 1B/LF,
# Figgins 2B/utility, Guillen RF/any outfield, Ortiz 1B/DH; Santana and Halladay 0, Farnsworth 10. No player's
# position is DH (9): it's a secondary only. A hitter's secondary the same as his position is none; every pitcher's is
# the other role (a starter's 10, a reliever's 0). 13 is the game's "Util" (text 3719), which it doesn't define: some
# who have it are catchers (Hammock C/Util; Marrero and Inge were catchers), so it isn't "anywhere but catcher"
# Named as the game names them (feeng.loc 3700-3719 and the player screen's Second Position list, 9669-9675): SP and
# RP, and IF, OF and UTIL. There's no closer here: the database and the saves have only 0 and 10 for a pitcher (the
# 692 starters and 737 relievers of the database); closer, setup and the rest are the team's bullpen jobs
PRIMARY = {1: "C", 2: "1B", 3: "2B", 4: "3B", 5: "SS", 6: "LF", 7: "CF", 8: "RF", 0: "SP", 10: "RP"}
SECONDARY = {1: "C", 2: "1B", 3: "2B", 4: "3B", 5: "SS", 6: "LF", 7: "CF", 8: "RF", 11: "OF", 12: "IF", 13: "UTIL",
             9: "DH"}
# the Edit Player screen's Second Position list (default.xbe 0x4BF930): None (his own position's code), then C ... RF
# but his own, OF, IF and UTIL; a pitcher's is None only (the other role). No DH, though the database gives it to 54
# players (Ortiz 1B/DH): a DH he has stays, it isn't offered. The screen's text has 1B/3B, 2B/SS and LF/RF too
# (9670-9673), but nothing ever adds them: there's no code for them
SECOND_CHOICES = (1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 13)


def second_choices(primary, current=None):
    """the secondary positions the game offers a position player at this position (and the one he has, a DH)"""
    return [c for c in SECOND_CHOICES if c != primary] + ([current] if current == 9 and primary != 9 else [])
PITCHER = (0, 10)
# ---- the rest of a player: (name, label, where, bit, width, kind). Bits as MVP-Roster-Toolkit-Native's
# database_layouts.json has them: "rec" the 60-byte record as the save keeps it (not turned), "L"/"R" his 16-byte
# rows in the vs-LHP and vs-RHP tables (9 and 10), "pit" his pitching record (the toolkit's bits + 32 in the 24 bytes
# _bits reads: its stamina at 0 is our 32). Checked against what the editor already reads for 1,600 players (speed,
# fielding, range, arm, durability, stealing, number; contact and power; stamina and fastball control: all the
# same), and by sense: Pierre's bunting 15 of 15, Pettitte's pickoff 15, Guerrero chasing breaking balls (15),
# Sheffield 57% to left, Dunn's 12% home runs. Kinds: "r" a 4-bit rating shown as the game shows them (0-99), "n"
# a number from 0 to the field's top, "b" yes or no, "%" a share: left + center + right is 100, and fly balls + line
# drives + ground balls + home runs is 100, against each hand.
DETAILS = [("discipline", "Plate discipline", "rec", 104, 4, "r"), ("bunting", "Bunting", "rec", 71, 4, "r"),
           ("starpower", "Star power", "rec", 116, 3, "n"), ("prospect", "Top prospect", "rec", 119, 1, "b")]
for _h, _t in (("R", "vs RHP"), ("L", "vs LHP")):
    for _a, _an, _b in (("chase", "Chases", 32), ("take", "Takes", 44), ("miss", "Misses", 56)):
        for _i, (_p, _pn) in enumerate((("fb", "fastballs"), ("slow", "slow breaking balls"), ("hard", "hard breaking balls"))):
            DETAILS.append((f"{_a}_{_p}_{_h}", f"{_an} {_pn} {_t}", _h, _b + 4 * _i, 4, "r"))
    for _p, _pn, _b in (("lf", "To left", 68), ("cf", "To center", 75), ("rf", "To right", 82), ("hr", "Home runs", 89),
                        ("fly", "Fly balls", 96), ("ld", "Line drives", 103), ("gb", "Ground balls", 110)):
        DETAILS.append((f"{_p}_{_h}", f"{_pn} {_t} (%)", _h, _b, 7, "%"))
DETAILS += [("pickoff", "Pickoff move", "pit", 7 + 32, 4, "r"), ("delivery", "Delivery", "pit", 128 + 32, 7, "n")]
DETAILS += [(n, t, "rec", b, w, "n") for n, t, b, w in (
    ("stance", "Batting stance", 169, 7), ("swing", "Swing", 168, 1), ("face", "Face", 205, 10),
    ("hair", "Hair style", 177, 4), ("hair_colour", "Hair colour", 185, 3), ("facial_hair", "Facial hair", 195, 3),
    ("skin", "Skin tone", 181, 4), ("body", "Body type", 216, 2), ("bat_colour", "Bat colour", 192, 3),
    ("glove_colour", "Glove colour", 188, 3), ("batting_gloves", "Batting gloves", 220, 1),
    ("wristband", "Wristband", 202, 3), ("elbow_guard", "Elbow guard", 198, 2), ("shin_guard", "Shin guard", 200, 2),
    ("socks", "Socks", 218, 2), ("catcher_mask", "Catcher's mask", 176, 1))]
DETAIL = {d[0]: d for d in DETAILS}
# The Edit Player screen's names for these two (the texts of fes_createaplayer.fel's BATSTANCETL and PITCHDELIVERYTL),
# by the number the save has, and the order it lists them in (0x5C7760, 0x5C7868). The number is the animation's file
# in data/anims/anims.big: SIGB0000 to SIGB0065, SIGP0000 to SIGP0058
NAMED = {
    "stance": ("Generic", "Bent", "Crouched", "Upright", "Open", "High", "Closed", "A. Jones", "M. Ramirez", "Sosa",
               "M. Ordonez", "Thome", "V. Guerrero", "Piazza", "Ichiro", "Giambi", "Garciaparra", "Griffey Jr.",
               "L. Gonzalez", "Sheffield", "Bagwell", "A. Rodriguez", "Jeter", "Generic 3", "Beltre", "Everett",
               "D. Ortiz", "Generic 2", "B. Williams", "Durham", "Fullmer", "Walker", "Counsell", "J. Franco", "Vina",
               "Renteria", "B. Boone", "Klesko", "Delgado", "Alou", "Lofton", "Sierra", "Burnitz", "C. Jones",
               "Thomas", "Green", "J. Gonzalez", "Floyd", "H. Matsui", "Helton", "Giles", "Glaus", "A. Pujols",
               "B. Ruth", "L. Gehrig", "R. Jackson", "J. Morgan", "R. Carew", "T. Cobb", "Y. Berra", "H. Wagner",
               "Classic 1", "Classic 2", "Classic 3", "K. Matsui", "E. Chavez"),
    "delivery": (*(f"Style {n}" for n in range(1, 11)), "R. Johnson", "Nomo", "Ishii", "Maddux", "K. Brown",
                 "P. Martinez", "Kim", "Schmidt", "Nelson", "Hasegawa", "O. Hernandez", "Park", "Mussina", "Wakefield",
                 "Style 11", "Lowe", "Weber", "Ohka", "Smoltz", "Pettitte", "Rivera", "D. Wells", "Schilling",
                 "Glavine", "D. Willis", "E. Gagne", "R. Halladay", "J. Seo", "B. Zito", "M. Mulder", "M. Morris",
                 "Moyer", "Hoffman", "M. Redman", "Ol. Perez", "M. Prior", "W. Johnson", "J. Marichal", "N. Ryan",
                 "S. Paige", "B. Gibson", "C. Hunter", "T. Seaver", "Classic 1", "Classic 2", "Classic 3", "T. Hudson",
                 "Foulke", "Oswalt")}
OWN = {field: len(names) for field, names in NAMED.items()}
# MVP 06's, deliveries from 59 and stances from 66, there with the mod "MVP 06 Content" (tools/installer/windups06.py),
# by its Edit Player's names
NAMED["delivery"] += tuple("06 " + n for n in (
    "Overhand 1", "Overhand 2", "Overhand 3", "3/4 Release 1", "3/4 Release 2", "3/4 Release 3", "Sidearm 1",
    "Overhand 4", "Overhand 5", "Overhand 6", "3/4 Release 4", "3/4 Release 5", "3/4 Release 6", "Sidearm 2",
    "Sidearm 3", "Sidearm 4", "Sub 1", "Overhand 7", "Overhand 8", "Overhand 9", "3/4 Release 7", "3/4 Release 8",
    "3/4 Release 9", "Sidearm 5", "Sidearm 6", "Sub 2", "Knuckler"))
NAMED["stance"] += tuple(f"06 {way} {n}" for n in range(1, 13) for way in ("Normal", "Open", "Closed"))
ORDER06 = {"stance": (*range(0, 36, 3), *range(1, 36, 3), *range(2, 36, 3)), "delivery": (
    0, 1, 2, 7, 8, 9, 17, 18, 19, 3, 4, 5, 10, 11, 12, 20, 21, 22, 6, 13, 14, 15, 23, 24, 16, 25, 26)}
mod06 = lambda field: False  # whether that mod is on, with this in it (the Launcher sets it)
NAMED_ORDER = {
    "stance": (0, 27, 23, 1, 6, 2, 5, 4, 3, 61, 62, 63, 39, 20, 24, 59, 36, 42, 57, 65, 58, 32, 38, 29, 25, 47, 33, 30,
               16, 54, 15, 50, 51, 46, 18, 45, 17, 12, 49, 14, 55, 22, 7, 43, 37, 40, 48, 64, 56, 10, 26, 13, 52, 8, 35,
               21, 53, 19, 41, 9, 44, 11, 34, 60, 31, 28),
    "delivery": (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 24, 53, 54, 55, 14, 57, 35, 50, 33, 36, 19, 20, 42, 56, 51, 12, 10, 46,
                 16, 25, 13, 47, 15, 40, 41, 39, 22, 18, 11, 27, 58, 49, 21, 44, 29, 45, 43, 30, 48, 32, 17, 52, 37, 28,
                 23, 26, 31, 34, 38)}


def named(field, v):
    """a stance's or delivery's name; a number past the game's own (a mod's, say) stays a number"""
    return NAMED[field][v] if isinstance(v, int) and 0 <= v < len(NAMED[field]) else str(v)


def named_list(field):
    """the names in the game's order, MVP 06's after them when they're there"""
    more = [OWN[field] + v for v in ORDER06[field]] if mod06(field) else []
    return [NAMED[field][v] for v in (*NAMED_ORDER[field], *more)]


def named_value(field, text):
    """the number of a name picked"""
    return NAMED[field].index(text) if text in NAMED[field] else int(text)


SPRAY = (("lf", "cf", "rf"), ("hr", "fly", "ld", "gb"))
LINE_POS = ("P", "C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH")
TEAMS_AT = 0x1B3F  # (the team table: 126 x 60 bytes, the club's index; word 3 bits 29-31 its expectation)
LEVELS, STATUS_HIT, STATUS_PIT = N.STATUS_LEVELS, N.STATUS_HIT, N.STATUS_PIT  # (the status: news05.role_check)
LINEUPS = ("vs RHP with DH", "vs RHP without DH", "vs LHP with DH", "vs LHP without DH")
ROLES = ("SP", "LR", "MR", "SU", "CP")
ROLE_NAMES = dict(SP="Starters", LR="Long relief", MR="Middle relief", SU="Setup", CP="Closer")
# the Edit Player screen's player info, in the same record (checked against the database's own columns for 2,921
# players, and real players): f04 his number (column 2: Sweeney 29, Jeter 2, Pujols 5), f08 bats (column 3: 0 R, 1 L,
# 2 S: Figgins and Teixeira 2, Damon and Ortiz 1), f09 throws (column 4), f02 height (inches over 48: Sweeney 6'3"),
# f03 weight (pounds over 100: Sweeney 225, Figgins 160), bits 304-318 his birth date (column 45, days with 1 the
# first of January 1948: Damon 1973-11-05, Ortiz 1975-11-18, Jeter 1974-06-26)
BATS, THROWS = ("R", "L", "S"), ("R", "L")
SUSPENSION = 49  # (the injury kind a suspension is: the game's text for it, and Baldelli's 6 days in 2009)
BORN_1 = datetime.date(1948, 1, 1)
MAX_PAY = 256 * 100_000  # (f18 is 8 bits: $100,000 to $25.6M)
MAX_YEARS = 5  # (f19 has room for 7, and a new dynasty's longest real deals use it: Beltran 7, Pujols 6)


class EditError(Exception):
    pass


def _stats_list(x):
    """(where the 1800-entry key list starts, where the 20-byte records start)"""
    import dynasty05 as DY
    with DY._in_lib():
        import tablesconv as T
    tg = T.tags(x, T.TX)
    for a in range(tg[16], tg[18] - 32, 4):
        cap_, n = struct.unpack_from("<II", x, a)
        if cap_ == 1800 and 0 < n <= 1800:
            k, r1, r2 = struct.unpack_from("<III", x, a + 8)
            if r1 == r2 and r1 < 1800:
                return a + 8, a + 8 + 12 * 1800
    raise EditError("this save's pitching records aren't where they should be")


def _pitch_rows(x):
    start, base = _stats_list(x)
    rows = {}
    for i in range(1800):
        k, r1, r2 = struct.unpack_from("<III", x, start + 12 * i)
        if r1 == r2 and r1 < 1800:
            rows[k] = base + 20 * r1
    return rows


def _tags(x):
    import dynasty05 as DY
    with DY._in_lib():
        import tablesconv as T
    return T.tags(x, T.TX)


def _key_rows(x):
    """{key: row} of the 3250-entry player key list (region 6-8)"""
    tg = _tags(x)
    for a in range(tg[6], tg[6] + 1024, 4):
        if struct.unpack_from("<II", x, a) == (3250, 3250):
            return {struct.unpack_from("<I", x, a + 8 + 12 * i)[0]: struct.unpack_from("<I", x, a + 12 + 12 * i)[0]
                    for i in range(3250)}
    raise EditError("this save's player list isn't where it should be")


def _stat_rows(x):
    start, _ = _stats_list(x)
    out = {}
    for i in range(1800):
        k, r1, r2 = struct.unpack_from("<III", x, start + 12 * i)
        if r1 == r2 and r1 < 1800 and k:
            out[k] = r1
    return out


def _player_spans(x, row3, row18):
    """[(offset, length)] of a player's bytes in every per-player table"""
    tg = _tags(x)
    out = [(("t", t), tg[t] + 4 + size * row3, size) for t, size in T3250]
    out += [(("r16", off), tg[16] + off + 4 + size * row3, size) for off, size in R16]
    if row18 is not None:
        _, base = _stats_list(x)
        out.append((("pitch", 0), base + 4 + 20 * row18, 20))  # (his own five words: see CURRENT)
        out += [(("t", t), tg[t] + 4 + size * row18, size) for t, size in T1800]
    return out


def _record(x, row3):
    """his 60-byte record as the field layout reads it (turned by 24: FORMAT_NOTES 3.3)"""
    o = _tags(x)[8] + 4 + 60 * row3
    raw = x[o:o + 60]
    return o, bytearray(raw[24:] + raw[:24])


def _fields(r):
    import dynasty05 as DY
    with DY._in_lib():
        import packe_decomp_layout as L
    return L.xb_fields(bytes(r))


def _set_fields(r, **values):
    import dynasty05 as DY
    with DY._in_lib():
        import packe_decomp_layout as L
    for wi, w in enumerate(L.WORDS):
        if w[0][1] == "u16":
            continue
        o = L.WOFF[wi]
        v = struct.unpack_from("<I", r, o)[0]
        pos = 0
        for n, wd in w:
            if n in values:
                v = (v & ~(((1 << wd) - 1) << pos)) | ((values[n] & ((1 << wd) - 1)) << pos)
            pos += wd
        struct.pack_into("<I", r, o, v)


MARKER = b"\x0d\xf0\xef\xbe"


def _history_groups(x):
    """the player history (marker 5, FORMAT_NOTES 3.6): (where its count is, [(key, the group's bytes)] in the order
    the save keeps them (by key, as signed ints), where the groups end: the stream-end marker)"""
    import re
    marks = [m.start() for m in re.finditer(re.escape(MARKER), x)]
    if len(marks) < 7:
        raise EditError("this save's sections aren't where they should be")
    at = marks[5] + 4
    n = struct.unpack_from("<I", x, at)[0]
    q, out = at + 4, []
    for _ in range(n):
        k, c = struct.unpack_from("<IB", x, q)
        out.append((k, bytes(x[q:q + 5 + 20 * c])))
        q += 5 + 20 * c
    if q != marks[6]:
        raise EditError("this save's player history isn't laid out as it should be")
    return at, out, q


def _signed(k):
    return k - (1 << 32) if k >= 1 << 31 else k


class Editor:
    def __init__(self, folder):
        C, _ = S._lib()
        self.folder = folder
        with open(os.path.join(folder, "data.dat"), "rb") as f:
            self.file = f.read()
        try:
            signed = C.verify_xbox(self.file)
            self.meta = C.parse_xbox(self.file) if signed else None
        except (AssertionError, struct.error, ValueError, IndexError):  # (empty, or another game's or console's)
            raise EditError("that isn't an MVP Baseball 2005 Xbox save")
        if not signed:
            raise EditError("that save's signature doesn't check out; it's left as it is")
        self.kind = self.meta.get("typ")
        if self.kind not in ("Dynasty", "Rosters", "Owner Mode"):
            raise EditError("players can be changed in dynasty, owner mode and roster saves")
        self.owner = None
        if self.kind == "Owner Mode":  # (worked on as the dynasty it holds: the owner's two sections kept aside)
            import owner05 as OW
            import dynasty05 as DY
            try:
                dyn, s4, s5 = OW.split(self.meta["payload"], DY.XB_LEN)
            except OW.OwnerError as e:
                raise EditError(str(e))
            self.owner = (s4, s5)
            self.x = bytearray(dyn)
        else:
            self.x = bytearray(self.meta["payload"])
        self.changed = []
        self.save = self._roster_save() if self.rosters else N.read_save(self.file)

    # ---- roster saves: the same player tables as a dynasty (the roster body is the first part of a dynasty's
    # payload, 734 bytes on), but no season: its 126 teams' rosters start at 0x35F8 (after a u32 126), each a dynasty
    # block's shape with a 44-byte tail (MVP-Roster-Toolkit-Native's FORMAT-REFERENCE; the walk ends at 0x12E69 as it
    # says), the first 30 the big-league clubs in the franchises' order (each checked by its players' clubs)
    @property
    def rosters(self):
        return self.kind == "Rosters"

    def _roster_blocks(self):
        x, o = self.x, 0x35F8
        if struct.unpack_from("<I", x, o - 4)[0] != 126:
            raise EditError("this roster save's teams aren't where they should be")
        out = []
        for _ in range(126):
            out.append(o)
            n = struct.unpack_from("<I", x, o + 292)[0]
            p = o + 300 + 4 * n
            for cap in (5, 3, 4, 2, 1):
                p += cap
                p += 8 + struct.unpack_from("<I", x, p)[0]
            o = p + 44
        out.append(o)
        return out

    def _roster_save(self):
        """the parts of news05.read_save the editor uses, from a roster save: names, rosters (the 30 clubs' 25),
        placed (every rostered player's team, 0-125)"""
        names = {}
        for k, row in self._rows().items():
            if row < 3250:
                r = _record(self.x, row)[1]
                nm = (bytes(r[8:20]).split(b"\0")[0] + b" " + bytes(r[20:36]).split(b"\0")[0]).decode("latin-1").strip()
                if nm:
                    names[k] = nm
        bl = self._roster_blocks()
        placed, rosters = {}, {}
        for i in range(126):
            keys = [k for k in struct.unpack_from("<25I", self.x, bl[i] + 192) if k and k != 0xFFFFFFFF]
            for k in keys:  # (his own club, not the All-Star teams or EA's bonus teams, which borrow players)
                if i not in (30, 31) and (i not in N.BONUS_TEAMS or k in N.LEGENDS):
                    placed.setdefault(k, i)
            if i < 30:
                rosters[i] = keys
        return dict(names=names, rosters=rosters, placed=placed, contracts={}, listed={}, games=[])

    # ---- players --------------------------------------------------------------------------------------------
    # (where the tables are and which row each player has don't change with an edit: found once)
    def _tg(self):
        if "_tg_" not in self.__dict__:
            self._tg_ = _tags(bytes(self.x))
        return self._tg_

    def _rows(self):
        if "_rows_" not in self.__dict__:
            self._rows_ = _key_rows(bytes(self.x))
        return self._rows_

    def _prows(self):
        if "_prows_" not in self.__dict__:
            self._prows_ = _pitch_rows(bytes(self.x))
        return self._prows_

    def name(self, k):
        return self.save["names"].get(k, f"player {k}")

    def find(self, text):
        t = text.lower().strip()
        return sorted(((k, n) for k, n in self.save["names"].items() if t in n.lower()), key=lambda kn: kn[1])

    # ---- pitches --------------------------------------------------------------------------------------------
    def _bits(self, k):
        at = self._prows().get(k)
        if at is None:
            raise EditError(f"{self.name(k)} has no pitching record in this save")
        return at, int.from_bytes(self.x[at:at + 24], "little")

    def pitches(self, k):
        try:
            at, v = self._bits(k)
        except EditError:
            return None
        f = lambda p: (v >> p) & 127
        if not f(45) or not f(52):
            return None
        out = []
        for p, t in SLOTS:
            kind = (v >> t) & 15
            out.append(dict(kind=kind, name=PITCHES.get(kind, ""), movement=f(p) & 15, way=(f(p) >> 4) & 7,
                            control=f(p + 7), velocity=f(p + 14)) if kind else None)
        return dict(stamina=f(32), current=f(CURRENT), fastball=dict(control=f(45), velocity=f(52)), pitches=out)

    def break_name(self, k, way):
        """BREAK_NAMES' name of the way a pitch of his breaks (from his own arm side)"""
        return BREAK_NAMES[8 - way if way and self.info(k)["throws"] == 1 else way]

    def break_way(self, k, name):
        """the record's number for a BREAK_NAMES name, for the hand he throws with"""
        way = next(w for w, n in BREAK_NAMES.items() if n == name)
        return 8 - way if way and self.info(k)["throws"] == 1 else way

    def usual_break(self, k, kind):
        """the name of the way a pitch of this type usually breaks"""
        return self.break_name(k, self._break(k, kind))

    def set_pitch(self, k, slot, kind, movement, control, velocity, way=None):
        """one of pitches 2-5; way: the way it breaks (0-7), else as it did, or as its type does when it's another"""
        if not 0 <= slot < 4:
            raise EditError("a pitcher has four pitches besides his fastball (slots 0-3)")
        if kind and kind not in PITCHES:
            raise EditError(f"no pitch type {kind}")
        at, v = self._bits(k)
        p, t = SLOTS[slot]
        old, was = (v >> (p + 4)) & 7, (v >> t) & 15
        if not kind and not was:
            return  # (an empty one stays as it is: the game keeps numbers in some)
        if way is not None and not 0 <= way <= 7:
            raise EditError(f"no way to break {way}")
        if not kind:
            way = 0
        elif way is None:  # (another pitch: it breaks as that type does)
            way = old if kind == was else self._break(k, kind)
        v &= ~(15 << t)
        v |= (kind & 15) << t
        for off, val, top in ((0, movement, 15), (7, control, 100), (14, velocity, 100)):
            if not 0 <= val <= top:
                raise EditError(f"{val} is out of range (0-{top})")
            v &= ~(127 << (p + off))
            v |= (val & 127) << (p + off)
        v |= way << (p + 4)
        self.x[at:at + 24] = v.to_bytes(24, "little")
        self._note(k, ratings=True)
        self.changed.append(f"{self.name(k)}: pitch {slot + 2} set to {PITCHES.get(kind, 'none')}")

    def _break(self, k, kind):
        """the way a pitch of this type breaks for him (BREAKS; mirrored for a left-hander)"""
        d = BREAKS.get(kind, 4)
        return 8 - d if self.info(k)["throws"] == 1 else d

    def settle_breaks(self, root=None):
        """the pitchers whose pitches an earlier Save Editor left breaking straight up (BREAK_NEVER_0; with root, any
        League News' ledger says were changed here too) put right: as the newest backup of this save that still has
        them, else the game's database, had each pitch, else its type's usual way: [names]"""
        edited, bad = set(), {}
        if root:
            try:
                edited = {int(k) for k, e in (N.read_ledger(root, self.save).get("edits") or {}).items()
                          if e.get("ratings")}
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
        for k in self._prows():
            if k not in self.save["names"] or self.pitches(k) is None:
                continue
            _, v = self._bits(k)
            has = [(j, (v >> t) & 15) for j, (p, t) in enumerate(SLOTS) if (v >> t) & 15 and not (v >> (p + 4)) & 7]
            if has and (k in edited or any(kind in BREAK_NEVER_0 for _, kind in has)):
                bad[k] = dict(has)
        if not bad:
            return []
        for k, ways in self._old_breaks(root, bad).items():
            at, v = self._bits(k)
            for j, way in ways.items():
                v |= way << (SLOTS[j][0] + 4)
            self.x[at:at + 24] = v.to_bytes(24, "little")
        return [self.name(k) for k in bad]

    def _old_breaks(self, root, bad):
        """{key: {slot: way}} for bad {key: {slot: pitch type}}: from the save's backups, newest first, the database,
        or the type (settle_breaks)"""
        out = {k: {} for k in bad}
        left = lambda: any(len(out[k]) < len(bad[k]) for k in bad)
        C, _ = S._lib()
        for _, folder in reversed(earlier_copies(root, self.folder)) if root else ():
            if not left():
                break
            try:
                with open(os.path.join(folder, "data.dat"), "rb") as f:
                    x = C.parse_xbox(f.read())["payload"]
                if self.owner:
                    import owner05 as OW
                    import dynasty05 as DY
                    x = OW.split(x, DY.XB_LEN)[0]
                rows, pits = _key_rows(x), _pitch_rows(x)
                for k, want in bad.items():
                    if k not in pits or rows.get(k, 3250) >= 3250 or \
                            _record(x, rows[k])[1][20:36] != _record(self.x, self._row(k))[1][20:36]:
                        continue  # (another player: the game gives a retired one's key to a rookie)
                    v = int.from_bytes(x[pits[k]:pits[k] + 24], "little")
                    for j, kind in want.items():
                        p, t = SLOTS[j]
                        if j not in out[k] and (v >> t) & 15 == kind and (v >> (p + 4)) & 7:
                            out[k][j] = (v >> (p + 4)) & 7
            except Exception:  # (one that can't be read: the next)
                continue
        base = {}
        if root and left():
            try:
                base = N.Database(root).pitchers
            except Exception:
                pass
        for k, want in bad.items():
            row = base.get(k) or {}
            same = str(row.get(1, "")).strip().lower() == self.first_last(k)[1].strip().lower()
            for j, kind in want.items():
                if j in out[k]:
                    continue
                try:  # (type, movement, way, control, velocity from column 8 on, five a pitch)
                    way = int(row[10 + 5 * j]) if same and int(row[8 + 5 * j]) == kind else 0
                except (KeyError, ValueError):
                    way = 0
                out[k][j] = way if 1 <= way <= 7 else self._break(k, kind)
        return out

    def restore_pitches(self, k, other):
        """his pitches 2-5 copied from another Editor (an earlier save of the same dynasty)"""
        at, v = self._bits(k)
        _, w = other._bits(k)
        lo, hi = PITCH_BITS
        mask = ((1 << (hi - lo)) - 1) << lo
        v = (v & ~mask) | (w & mask)
        self.x[at:at + 24] = v.to_bytes(24, "little")
        self._note(k, ratings=True)
        self.changed.append(f"{self.name(k)}: pitches restored from {other.meta.get('name', 'another save')}")

    # ---- retired players ------------------------------------------------------------------------------------
    def blanks(self):
        """the keys of the blank player records (no name: 25 in every save), the ones not used yet"""
        x = bytes(self.x)
        rows = _key_rows(x)
        out = []
        for k, row in rows.items():
            _, r = _record(x, row)
            if not r[8:36].strip(b"\0") and k not in self.save["placed"] and k not in self.save["contracts"]:
                out.append(k)
        return sorted(out)

    def retired(self, other):
        """the players in another save (earlier) who are in no record of this one under their names: their keys now
        someone else's (or gone)"""
        here = self.save["names"]
        return sorted(((k, n) for k, n in other.save["names"].items() if here.get(k) != n
                       and n not in set(here.values())), key=lambda kn: kn[1])

    def skill(self, k, pitcher):
        """how good he is, one number: a pitcher's stuff (news05.pitch_score), a hitter's four hitting ratings"""
        if pitcher:
            r = self.save["pitch_ratings"].get(k)
            return N.pitch_score(r) if r else 0
        return sum(self.save["ratings"].get(k) or (0,)) / 4

    def spare(self, pitcher, avoid=()):
        """the free agent whose record a player brought back takes: one who'll never matter. An unsigned player on no
        roster, isn't a top prospect, and is among the weakest 20% of all the save's players of his kind (pitchers with
        pitchers, hitters with hitters): the weakest 10% first, among them one who has never played anywhere first,
        then the weakest. (His history,
        if he has one, goes: the player brought back gets his own.) The game's Free Agents screen lists the players on no roster with no contract (the 25
        blank records aren't among them: Wakefield, put in one, didn't show)"""
        x = bytes(self.x)
        stat = _stat_rows(x)
        sv = self.save
        kind = [k for k in sv["names"] if (sv.get("positions", {}).get(k) in ("RHP", "LHP")) == pitcher]
        scores = sorted(self.skill(k, pitcher) for k in kind)
        line10 = scores[len(scores) // 10] if scores else 0  # (the weakest 10%, and at most 20%)
        line = scores[len(scores) // 5] if scores else 0
        pool = [k for k in kind if k not in sv["placed"] and k not in sv["contracts"]
                and (k in stat) == pitcher and not sv.get("prospects", {}).get(k) and sv.get("born", {}).get(k)
                and k not in self.__dict__.get("_used", ()) and self.skill(k, pitcher) <= line]
        if not pool:
            raise EditError("this save has no spare free agent weak enough to give up his record")
        return min(pool, key=lambda k: (k in avoid, self.skill(k, pitcher) > line10, k in sv["history"],
                                        self.skill(k, pitcher), k))

    # ---- a new player: a spare free agent's record made over (as unretire does, with the game's records) --------
    LEVELS = {"Prospect": 45, "Average": 60, "Good": 70, "Star": 82}

    def worst_free_agent(self, pitcher):
        """the free agent with the lowest overall (the lists' OVR: his 0-1 value) among the pitchers or the hitters
        (a pitcher's record has a pitching line, a hitter's none, so a new player takes one of his own kind): the one
        at the bottom of the Free Agents list"""
        stat = _stat_rows(bytes(self.x))
        pool = [k for k in self.free_agents() if (self.positions(k)[0] in PITCHER) == pitcher
                and (k in stat) == pitcher and self.save.get("born", {}).get(k)
                and k not in self.__dict__.get("_used", ())]
        if not pool:
            raise EditError(f"this save has no {'pitcher' if pitcher else 'hitter'} free agent to make over")
        return min(pool, key=lambda k: (self._trade_facts(k)[0], k))

    def create_player(self, first, last, primary, bats, throws, born, level="Average", number=None, height=73,
                      weight=195, db=None):
        """a new free agent in the worst free agent's record (worst_free_agent: the lowest overall of his kind), his stats, history, contract, injury, star
        and prospect marks cleared, then named, placed (primary: a PRIMARY code), his info set and every rating at
        level (LEVELS, or a number 0-100; the Players tab sets them one by one after). His key."""
        if primary not in PRIMARY:
            raise EditError("pick a position from the list")
        if self.rosters:
            raise EditError("roster saves have no free agents to make over")
        lvl = self.LEVELS.get(level, level)
        if not isinstance(lvl, int) or not 20 <= lvl <= 100:
            raise EditError("pick a starting level")
        pit = primary in PITCHER
        b = self.worst_free_agent(pit)
        self.__dict__.setdefault("_used", set()).add(b)
        gone = self.name(b)
        x = bytes(self.x)
        for w, do, n in _player_spans(x, _key_rows(x)[b], _stat_rows(x).get(b)):
            if w not in KEEP:
                self.x[do:do + n] = bytes(n)  # (his stats and the rest: cleared, as for a player brought back)
        o, r = _record(self.x, _key_rows(x)[b])
        _set_fields(r, f07=2, f16=0, f17=0, f18=0, f19=0, f1A=0, f1C=0, f1D=100, f1E=0, f1F=0, f33=0,
                    f34=2, f35=2, f36=2)  # (no portrait, no stars, no contract, rested, not hurt, a content deal)
        self.x[o:o + 60] = bytes(r[36:] + r[:36])
        self.set_history(b, None)
        self.save["history"].pop(b, None)
        for d in ("careers",):
            for side in (self.save.get(d) or {}).values():
                side.pop(b, None)
        for d in ("stars", "prospects"):
            (self.save.get(d) or {}).pop(b, None)
        mark = len(self.changed)
        self.set_name(b, first, last)
        self.set_positions(b, primary, None if pit else primary)
        info = self.info(b)
        self.set_info(b, info["number"] if number is None else number, bats, throws, height, weight, born)
        if pit:
            self.set_pitching(b, lvl, lvl, min(100, lvl + 10))
            self.set_ratings(b, durability=lvl)
            for i, pp in enumerate(self.pitches(b)["pitches"]):
                if pp:
                    self.set_pitch(b, i, pp["kind"], round(lvl * 15 / 100), lvl, pp["velocity"])
        else:
            self.set_ratings(b, **{n: lvl for n, _, _ in RATINGS})
        del self.changed[mark:]
        self.changed.append(f"{first} {last}".strip() + f" created as a free agent ({PRIMARY[primary]}, in place of "
                            f"{gone}, an unsigned free agent)")
        return b

    def unretire(self, other, k):
        """his records from the other save copied over a spare free agent's (spare), the rest of that player's lines
        cleared: he's a free agent, no team, no contract. (key he has now, name of the player he replaces)"""
        name = other.save["names"].get(k)
        if not name:
            raise EditError("that player isn't in the other save")
        if name in self.save["names"].values():
            raise EditError(f"{name} is still in this save: he hasn't retired")
        ox, x = bytes(other.x), bytes(self.x)
        src = {w: (o, n) for w, o, n in _player_spans(ox, _key_rows(ox)[k], _stat_rows(ox).get(k))}
        b = self.spare(other.save.get("positions", {}).get(k) in ("RHP", "LHP"))
        self.__dict__.setdefault("_used", set()).add(b)
        gone = self.save["names"].get(b, "")
        for w, do, n in _player_spans(x, _key_rows(x)[b], _stat_rows(x).get(b)):
            if w in KEEP and w in src:
                so, m = src[w]
                assert n == m
                self.x[do:do + n] = ox[so:so + n]
            elif w != ("t", 8):
                self.x[do:do + n] = bytes(n)  # (the other player's lines: cleared)
        o, r = _record(self.x, _key_rows(x)[b])
        _set_fields(r, f18=0, f19=0, f1E=0, f1F=0)  # (a free agent: no contract, not hurt)
        self.x[o:o + 60] = bytes(r[36:] + r[:36])
        old_group = dict(_history_groups(ox)[1]).get(k)
        self.set_history(b, old_group)  # (his seasons, as the other save has them; the spare's go)
        self.changed.append(f"{name} brought back as a free agent (in place of {gone}, an unsigned free agent)")
        return b, gone

    def set_history(self, k, group):
        """his history group (the bytes of one, any key) as his, in its place by key, or None for none; the stream
        after it moves, its end marker says where it now ends, and the save's 0xBB55 filler keeps the length"""
        x = bytes(self.x)
        at, groups, end = _history_groups(x)
        groups = [(g_k, g) for g_k, g in groups if g_k != k]
        if group:
            groups.append((k, struct.pack("<I", k) + group[4:]))
            groups.sort(key=lambda kg: _signed(kg[0]))
        body = b"".join(g for _, g in groups)
        new = bytearray(x[:at]) + struct.pack("<I", len(groups)) + body
        new += MARKER + struct.pack("<I", len(new) + 4)
        fill = (b"\xbb\x55" * (len(x) // 2 + 2))[:len(x) - len(new)]
        if len(new) > len(x):
            raise EditError("the save has no room left for his history")
        self.x[:] = new + fill
        for c_ in ("_tg_", "_rows_", "_prows_"):  # (the tables after it may have moved)
            self.__dict__.pop(c_, None)

    # ---- contracts and ratings --------------------------------------------------------------------------------
    def _row(self, k):
        row = self._rows().get(k)
        if row is None or row >= 3250:
            raise EditError(f"{self.name(k)} isn't in this save's player list")
        return row

    def _note(self, k, **what):
        self.__dict__.setdefault("edits", {}).setdefault(k, {}).update(what)

    def contract(self, k):
        """(pay a year in dollars, years left with this season) or None: no contract"""
        f = _fields(_record(self.x, self._row(k))[1])
        return ((f["f18"] + 1) * 100_000, f["f19"]) if f["f19"] else None

    def set_contract(self, k, pay, years):
        if k not in self.save["placed"]:
            raise EditError(f"{self.name(k)} isn't on any roster: a free agent signs in the game")
        if not 100_000 <= pay <= MAX_PAY:
            raise EditError(f"the pay goes from $100K to ${MAX_PAY / 1e6:.1f}M a year")
        o, r = _record(self.x, self._row(k))
        if not 1 <= years <= max(MAX_YEARS, _fields(r)["f19"]):  # (a longer one he has already can stay)
            raise EditError(f"a contract runs 1 to {MAX_YEARS} years")
        _set_fields(r, f18=round(pay / 100_000) - 1, f19=years)
        self.x[o:o + 60] = bytes(r[36:] + r[:36])
        pay = (round(pay / 100_000)) * 100_000
        self._note(k, contract=[pay, years])
        self.changed.append(f"{self.name(k)}: contract set to ${pay / 1e6:.1f}M a year, {years} years")

    def payroll(self, db, k, pay=None):
        """his organization's payroll and budget, as the game weighs them: the contracts of every player on its four
        teams, majors and minors (the Royals' $91.7M against a $91.8M budget in the 2009 Opening Day save; Greinke's
        $6.2M made $20.0M put them over, and the game asked to cut players). pay: his new pay, in place of his own.
        dict(team, payroll, budget (dollars; None when the save has no record of it), user (the save's own team))"""
        import budget05 as BU
        i = self.save["placed"].get(k)
        if i is None or self.rosters:  # (a roster save has no budgets)
            return None
        org_of = lambda i_: db.org_of.get(db.team_at(i_), db.team_at(i_))
        org = org_of(i)
        total = 0
        for k_, i_ in self.save["placed"].items():
            if org_of(i_) == org:
                total += pay if k_ == k and pay is not None else (self.save["contracts"].get(k_) or (0, 0))[0]
        budget = None
        for r in range(BU.ORGS):
            o = BU.ORGS_AT + BU.ORG_SIZE * r
            if struct.unpack_from("<I", self.x, o)[0] == org:
                budget = struct.unpack_from("<H", self.x, o + BU.BUDGET_AT)[0] * BU.STEP + BU.BASE
        try:
            user = BU._team(bytes(self.x))[0] == org
        except BU.BudgetError:
            user = False
        return dict(team=BU.team_name(org), payroll=total, budget=budget, user=user)

    # The dynasty settings (the options object [db+4], saved by 0x19E990 at the payload's start after 13 ints: its
    # fields 0x1D8-0x1F8 at payload 0xF8 on, a u32 each, 1 on and 0 off); named by the Dynasty settings menu
    # (0x4F2F00: each item's setting number, 0x4C79E0 maps it to the field, and its feeng.loc label)
    OPTIONS_AT = 0xF8
    OPTIONS = ("trade_deadline", "cpu_trades", "fair_trades", "budgets", "budgets_owner", "financial_advisor",
               "rained_out", "energy_effect", "chemistry_effect")
    OPTION_FIELDS = (0x1D8, 0x1DC, 0x1E0, 0x1E4, 0x1E8, 0x1EC, 0x1F0, 0x1F4, 0x1F8)

    def options(self):
        """the dynasty's settings, {name: True/False}: Trade Deadline, CPU Initiated Trades, Fair Trades, Budgets
        (the one trades check; 0 in owner mode, which keeps its own, budgets_owner), Financial Advisor, Rained Out
        Games, Energy Level Effect, Team Chemistry Effect; None for a roster save"""
        if self.rosters:
            return None
        out = {}
        for n, f in zip(self.OPTIONS, self.OPTION_FIELDS):
            out[n] = struct.unpack_from("<I", self.x, self.OPTIONS_AT + f - 0x1D8)[0] != 0
        return out

    def trade_budgets(self, db, keys_a, keys_b):
        """each organization's payroll before and after a trade (keys_a, from one organization, for keys_b, from the
        other), against its budget: [dict(team, payroll, after, budget, over, exempt)] for side a then b, or None
        (a roster save: no budgets). over: the game, with the dynasty's Budgets option on, turns the trade down
        (0x495350's code 3: its budget room, 0x1C1090, less the pay coming in plus the pay going out, under 0: so
        the payroll after over the budget, even when the trade cuts it). exempt: your own club in owner mode (the
        game skips its check there)."""
        if self.rosters or not keys_a or not keys_b:
            return None
        pay = lambda ks: sum((self.save["contracts"].get(k) or (0, 0))[0] for k in ks)
        owner = getattr(self, "owner", None) is not None and bool(self.owner and self.owner[0])
        # (the budget test is part of the CPU's Fair Trades check, 0x495350, which the game skips with Fair Trades off:
        # so a trade is held to the budgets only with both Fair Trades and Budgets on)
        o_ = self.options() or {}
        on = o_.get("budgets", True) and o_.get("fair_trades", True)
        out = []
        for mine, theirs in ((keys_a, keys_b), (keys_b, keys_a)):
            p = self.payroll(db, mine[0])
            if not p or p["budget"] is None:
                out.append(None)
                continue
            after = p["payroll"] - pay(mine) + pay(theirs)
            exempt = owner and p["user"]
            out.append(dict(team=p["team"], payroll=p["payroll"], after=after, budget=p["budget"],
                            over=after > p["budget"] and not exempt and on, exempt=exempt, checked=on))
        return out

    def _table(self, t, row):
        o = self._tg()[t] + 4 + 16 * row
        return o, struct.unpack_from("<I", self.x, o)[0]

    def ratings(self, k):
        """{name: value} (RATINGS), as the game shows them"""
        row = self._row(k)
        f = _fields(_record(self.x, row)[1])
        out = {}
        for n, at, top in RATINGS:
            if isinstance(at, int):
                out[n] = (self._table(at, row)[1] >> top) & 127
            else:
                out[n] = f[at] if top == 100 else movement_shown(f[at])
        return out

    def set_ratings(self, k, **values):
        row = self._row(k)
        o, r = _record(self.x, row)
        fields = {}
        for n, at, top in RATINGS:
            if n not in values:
                continue
            v = int(values[n])
            if isinstance(at, int):
                if not 0 <= v <= 100:
                    raise EditError(f"{RATING_NAMES[n]}: {v} is out of range (0-100)")
                to, w = self._table(at, row)
                w = (w & ~(127 << top)) | (v << top)
                struct.pack_into("<I", self.x, to, w)
            else:
                if not 0 <= v <= 100:
                    raise EditError(f"{RATING_NAMES[n]}: {v} is out of range (0-100)")
                fields[at] = v if top == 100 else movement_kept(v)
        if fields:
            _set_fields(r, **fields)
            self.x[o:o + 60] = bytes(r[36:] + r[:36])
        self._note(k, ratings=True)
        self.changed.append(f"{self.name(k)}: ratings changed")

    def positions(self, k):
        """(his position, his secondary position or None): codes as PRIMARY and SECONDARY have them (a pitcher's
        secondary is None: it's always the other role)"""
        f = _fields(_record(self.x, self._row(k))[1])
        p, s = f["f05"], f["f06"] & 15
        return p, (None if p in PITCHER or s == p else s)

    def set_positions(self, k, primary, secondary=None):
        """his position and secondary position (None: none); a pitcher's secondary is set to the other role"""
        o, r = _record(self.x, self._row(k))
        f = _fields(r)
        was = f["f05"]
        if primary not in PRIMARY:
            raise EditError("pick a position from the list")
        if (primary in PITCHER) != (was in PITCHER):
            raise EditError(f"{self.name(k)} is a {'pitcher' if was in PITCHER else 'position player'}: a pitcher can "
                            "switch between SP and RP, and a position player between the field positions")
        if primary in PITCHER:
            sec = 10 - primary
        elif secondary is None or secondary == primary:
            sec = primary
        elif secondary in second_choices(primary, f["f06"] & 15):
            sec = secondary
        else:
            raise EditError("pick a secondary position from the list")
        _set_fields(r, f05=primary, f06=(f["f06"] & ~15) | sec)
        self.x[o:o + 60] = bytes(r[36:] + r[:36])
        self._note(k, position=[primary, sec])
        both = PRIMARY[primary] + ("" if primary in PITCHER or sec == primary else f", {SECONDARY[sec]} second")
        self.changed.append(f"{self.name(k)}: position set to {both}")

    def info(self, k):
        """{number, bats, throws, height, weight, born}: his player info (born a date, or None if he has none)"""
        r = _record(self.x, self._row(k))[1]
        f = _fields(r)
        b = (int.from_bytes(r, "little") >> 304) & 0x7FFF
        return dict(number=f["f04"], bats=f["f08"], throws=f["f09"], height=f["f02"] + 48, weight=f["f03"] + 100,
                    born=BORN_1 + datetime.timedelta(days=b - 1) if b else None)

    def set_info(self, k, number, bats, throws, height, weight, born):
        if not 0 <= number <= 99:
            raise EditError("the number is 0 to 99")
        if bats not in (0, 1, 2) or throws not in (0, 1):
            raise EditError("pick bats and throws from their lists")
        if not 60 <= height <= 90:
            raise EditError("the height is 5'0\" to 7'6\"")
        if not 120 <= weight <= 350:
            raise EditError("the weight is 120 to 350 pounds")
        had = self.info(k)
        if born is None and had["born"] is not None:
            raise EditError("he needs a birth date")
        days = (born - BORN_1).days + 1 if born else 0
        if born != had["born"] and (not 1 <= days < 0x8000 or not 15 <= self._year() - born.year <= 55):
            raise EditError("the birth date makes him younger than 15 or older than 55")
        if throws != had["throws"] and self.pitches(k):  # (his pitches break the other way from the other hand)
            at, v = self._bits(k)
            for p, _ in SLOTS:
                way = (v >> (p + 4)) & 7
                v = (v & ~(7 << (p + 4))) | ((8 - way if way else 0) << (p + 4))
            self.x[at:at + 24] = v.to_bytes(24, "little")
        o, r = _record(self.x, self._row(k))
        _set_fields(r, f04=number, f08=bats, f09=throws, f02=height - 48, f03=weight - 100)
        bits = int.from_bytes(r, "little") & ~(0x7FFF << 304) | (days << 304)
        r[:] = bits.to_bytes(60, "little")
        self.x[o:o + 60] = bytes(r[36:] + r[:36])
        self.changed.append(f"{self.name(k)}: player info set (#{number}, bats {BATS[bats]}, throws {THROWS[throws]}, "
                            f"{height // 12}'{height % 12}\", {weight} lb" + (f", born {born.isoformat()})" if born else ")"))

    # ---- trades: the roster blocks (FORMAT_NOTES 3.1) and the game's trade log (3.5) ------------------------------
    # A block: 4 lineups (the batting order and positions as roster-slot numbers), the 25 player keys at +192, a
    # second list (u32 n, u32, n keys: the same 25), the five pitching rings (slot numbers again) and a 45-byte tail
    # (u8, the club's trading block: 3 keys, 0 for none; then the disabled list). Lineups and rings name slots, so a
    # player traded in takes the slot, and so the lineup spot and rotation place, of the one traded away: hitters go
    # for hitters and pitchers for pitchers. Each trade goes into the game's log of its last 30 (each side: up to 3
    # keys, u8 count + 3 pad, the club's franchise key; u16 the day), as the game's trades are.
    def _blocks(self):
        if self.rosters:
            return self._roster_blocks()
        import dynasty05 as DY
        with DY._in_lib():
            import xb2gc as X
        return X._blocks(bytes(self.x), X.KEYX, X.SIG_X, 0x38CB)

    def roster(self, club):
        """the 25 player keys of big-league club 0-29 (the franchises' order), in slot order"""
        b = self._blocks()[club]
        return [k for k in struct.unpack_from("<25I", self.x, b + 192)]

    def _wire_at(self):
        """where the trade and move log starts (after the schedules), as news05.read_wire finds it"""
        import re
        x = bytes(self.x)
        marks = [m.start() for m in re.finditer(re.escape(N.MARKER), x)]
        return marks[2] + 4 + 16 + 28 * sum(N.SCHED_CAPS)

    # ---- a club's staff and lineups put right after a trade that changes its hitters and pitchers ---------------
    ROLE_CAPS = (5, 3, 4, 2, 1)  # (each role's room, ROLES' order: the save's role lists)

    def _splice(self, pos, old_len, new):
        """the payload with old_len bytes at pos replaced by new: what follows moves (the stream's end marker says
        where it now ends) and the 0x55/0xBB filler keeps the length"""
        import re
        x = self.x
        size = len(x)
        y = bytearray(x[:pos]) + bytes(new) + x[pos + old_len:]
        delta = len(new) - old_len
        marks = [m.start() for m in re.finditer(re.escape(MARKER), y)]
        end = next((q for q in reversed(marks) if q + 8 <= len(y) and
                    struct.unpack_from("<I", y, q + 4)[0] == q - delta + 4), None)
        if end is None:
            raise EditError("this save's stream end isn't where it should be")
        struct.pack_into("<I", y, end + 4, end + 4)
        stop = end + 8
        if len(y) > size and any(b not in (0x55, 0xBB) for b in y[size:]):
            raise EditError("the save has no room left for that")
        y = y[:stop] + bytes(0x55 if k % 2 == 0 else 0xBB for k in range(stop, size))
        x[:] = y[:size]
        for c_ in ("_tg_", "_rows_", "_prows_"):
            self.__dict__.pop(c_, None)

    def _fit(self, k, pos):
        """how well hitter k plays lineup position pos (LINE_POS index 1-9): 3 his position, 2 his second, 1 his
        second's group (OF, IF, UTIL) or the DH, 0 not at all"""
        p, s2 = self.positions(k)
        if pos == 9:
            return 1
        if p == pos:
            return 3
        if s2 == pos:
            return 2
        if (s2 == 11 and pos in (6, 7, 8)) or (s2 == 12 and pos in (2, 3, 4, 5)) or s2 == 13:
            return 1
        return 0

    def repair_block(self, blk, name="the club"):
        """after its 25 changed: its pitching staff's roles hold only pitchers (any short role filled from the
        pitchers it has, starters and the closer first, the rest of its pitchers in the bullpen) and its four
        lineups only hitters (a gap filled from the bench, the best fit for the position). The role lists change
        length as they need to (the save's later bytes move)."""
        o, at = self._lineup_at(blk)
        x = self.x
        keys = list(struct.unpack_from("<25I", x, o + 192))
        real = lambda s: s < 25 and keys[s] not in (0, 0xFFFFFFFF)
        is_p = lambda s: real(s) and self.positions(keys[s])[0] in PITCHER
        is_h = lambda s: real(s) and not is_p(s)
        old = {r: list(x[p + cap + 8:p + cap + 8 + c]) for r, (p, cap, c) in at.items()}
        roles = {r: [sl for sl in v if is_p(sl)] for r, v in old.items()}
        used = {sl for v in roles.values() for sl in v}
        # (nothing to do when the staff is all pitchers and all of them, and the lineups all hitters: a pitcher who
        # came for a hitter on the bench has no role yet)
        if roles == old and all(is_h(s) for i in range(4) for s in
                                [x[o + 48 * i + j] for j in range(1, 10) if x[o + 48 * i + j] != 255]) and \
                not any(is_p(sl) and sl not in used for sl in range(25)):
            return False
        val = lambda sl: self._trade_facts(keys[sl])[0]
        free = sorted((sl for sl in range(25) if is_p(sl) and sl not in used), key=val, reverse=True)

        def take(role, sources):
            want = len(old[role])
            while len(roles[role]) < want:
                pool = [sl for sl in free]
                if role == "SP":  # (a starter first)
                    pool.sort(key=lambda sl: (self.positions(keys[sl])[0] != 0, -val(sl)))
                if pool:
                    sl = pool[0]
                    free.remove(sl)
                else:
                    src = next((r for r in sources if roles[r]), None)
                    if src is None:
                        raise EditError(f"{name} would be short of pitchers for its staff")
                    sl = roles[src].pop()
                roles[role].append(sl)
        take("SP", ("LR", "MR", "SU"))
        take("CP", ("SU", "MR", "LR"))
        take("SU", ("MR", "LR"))
        for r in ("LR", "MR", "SU"):  # (no bullpen role left empty: the game's staffs always have one in each)
            if not roles[r]:
                if free:
                    roles[r].append(free.pop(0))
                    continue
                src = max(("LR", "MR", "SU"), key=lambda r2: len(roles[r2]))
                if len(roles[src]) < 2:
                    if blk >= 30:  # (a farm team: left as the game itself leaves some)
                        continue
                    raise EditError(f"{name} would be short of pitchers for its bullpen (it needs 9: five starters, a "
                                    "closer and one each in long relief, middle relief and setup)")
                roles[r].append(roles[src].pop())
        for sl in list(free):  # (the rest into the bullpen, where there's room)
            r = next((r for r in ("MR", "LR", "SU") if len(roles[r]) < self.ROLE_CAPS[ROLES.index(r)]), None)
            if r is None:
                raise EditError(f"{name} would have more pitchers than its staff has room for (15)")
            roles[r].append(sl)
            free.remove(sl)
        hitters = [sl for sl in range(25) if is_h(sl)]
        for i in range(4):
            b = o + 48 * i
            slots = list(x[b:b + 10])
            for pos in range(1, 10):
                if slots[pos] == 255 or is_h(slots[pos]):
                    continue
                bench = [sl for sl in hitters if sl not in slots[1:10]]
                if not bench:
                    raise EditError(f"{name} would be short of hitters for its lineups")
                slots[pos] = max(bench, key=lambda sl: (self._fit(keys[sl], pos), val(sl)))
            if not is_p(slots[0]):
                slots[0] = roles["SP"][0]
            x[b:b + 10] = bytes(slots)
        self._write_roles(blk, roles)
        return True

    def _pairs(self, keys_a, keys_b, where, posf=None):
        """who takes whose roster spot in a trade: big-leaguers paired first, hitters with hitters and pitchers with
        pitchers (starter with starter where they can), then the rest, a hitter for a pitcher"""
        posf = posf or (lambda k: self.positions(k)[0])
        pit = lambda k: posf(k) in PITCHER
        order = lambda k: (where[k] >= 30, posf(k))
        ha, pa = sorted((k for k in keys_a if not pit(k)), key=order), sorted((k for k in keys_a if pit(k)), key=order)
        hb, pb = sorted((k for k in keys_b if not pit(k)), key=order), sorted((k for k in keys_b if pit(k)), key=order)
        n_h, n_p = min(len(ha), len(hb)), min(len(pa), len(pb))
        return (list(zip(ha[:n_h], hb[:n_h])) + list(zip(pa[:n_p], pb[:n_p])) +
                list(zip(ha[n_h:] + pa[n_p:], hb[n_h:] + pb[n_p:])))

    def _block_counts(self, blks):
        """{block: (pitchers, hitters)} on those rosters"""
        out = {}
        for blk in blks:
            ks = [k for k in self.roster(blk) if k not in (0, 0xFFFFFFFF)]
            np_ = sum(1 for k in ks if self.positions(k)[0] in PITCHER)
            out[blk] = (np_, len(ks) - np_)
        return out

    def _mix_problem(self, pairs, where, counts, posf=None):
        """why a trade that moves pitchers for hitters can't be (or None): each roster it touches keeps a staff
        and lineups, at least 9 pitchers (five starters, a closer and one in each bullpen role, as every staff of the
        game's has), at most 15 (the roles' room), and 9
        hitters"""
        posf = posf or (lambda k: self.positions(k)[0])
        pit = lambda k: posf(k) in PITCHER
        change = {}
        for ka, kb in pairs:
            for blk, out_, in_ in ((where[ka], ka, kb), (where[kb], kb, ka)):
                change[blk] = change.get(blk, 0) + pit(in_) - pit(out_)
        for blk, dp in change.items():
            if not dp:
                continue
            np_, nh = counts[blk]
            np_, nh = np_ + dp, nh - dp
            who = "a farm team" if blk >= 30 else "a big-league club"
            least = 8 if blk >= 30 else 9  # (a farm team of the game's can have 8 and an empty long relief)
            if np_ < least:
                return (f"that leaves {who} with {np_} pitchers: it needs {least} (five starters, a closer and "
                        + ("two in the bullpen)" if blk >= 30 else "one each in long relief, middle relief and setup)"))
            if np_ > 15:
                return f"that leaves {who} with {np_} pitchers: its staff has room for 15"
            if nh < 9:
                return f"that leaves {who} with {nh} hitters: it needs 9"
        return None

    def org_blocks(self, club, db=None):
        """{player key: block} for big-league club 0-29 and, with db (news05.Database), its farm teams"""
        out = {k: club for k in self.roster(club) if k and k != 0xFFFFFFFF}
        if db is not None and not self.rosters:
            for f in self.farm(club, db):
                out.update({k: f for k in self.roster(f) if k and k != 0xFFFFFFFF})
        return out

    def trade(self, a, keys_a, b, keys_b, franchise_keys=None, db=None):
        """club a sends keys_a to club b for keys_b (clubs 0-29; franchise_keys: the 30 clubs' keys, the database's
        franchises, for the log). With db (news05.Database) the players can be on the clubs' farm teams too. Each
        player takes the roster spot of one going the other way (a hitter's a hitter's, a pitcher's a pitcher's,
        big-leaguer for big-leaguer first), so a prospect traded for a big-leaguer swaps levels with him"""
        if a == b or not (0 <= a < 30 and 0 <= b < 30):
            raise EditError("pick two different big-league clubs")
        if not keys_a or not keys_b:
            raise EditError("each club has to send at least one player")
        if len(keys_a) > 3 or len(keys_b) > 3:
            raise EditError("the game's trades are three players a side at most")
        oa, ob = self.org_blocks(a, db), self.org_blocks(b, db)
        for keys, r in ((keys_a, oa), (keys_b, ob)):
            if len(set(keys)) != len(keys) or any(k not in r for k in keys):
                raise EditError("a player in the trade isn't in that club's organization" if db is not None else
                                "a player in the trade isn't on that club's 25")
        where = {**oa, **ob}
        pit = lambda k: self.positions(k)[0] in PITCHER
        ha, pa = [k for k in keys_a if not pit(k)], [k for k in keys_a if pit(k)]
        hb, pb = [k for k in keys_b if not pit(k)], [k for k in keys_b if pit(k)]
        mixed = len(ha) != len(hb)
        if len(keys_a) != len(keys_b):
            raise EditError("both sides have to send the same number of players (each takes the other's roster "
                            "spot)")
        pairs = self._pairs(keys_a, keys_b, where)
        if mixed:
            err = self._mix_problem(pairs, where, self._block_counts({where[k] for k in keys_a + keys_b}))
            if err:
                raise EditError(err)
        blocks = self._blocks()
        x = self.x
        for ka, kb in pairs:
            for blk, out_, in_ in ((where[ka], ka, kb), (where[kb], kb, ka)):
                o = blocks[blk]
                slot = list(struct.unpack_from("<25I", x, o + 192)).index(out_)
                struct.pack_into("<I", x, o + 192 + 4 * slot, in_)
                n = struct.unpack_from("<I", x, o + 292)[0]
                for i in range(min(n, 64)):
                    if struct.unpack_from("<I", x, o + 300 + 4 * i)[0] == out_:
                        struct.pack_into("<I", x, o + 300 + 4 * i, in_)
            self.save["placed"][ka], self.save["placed"][kb] = where[kb], where[ka]
        if mixed:  # (each club's staff and lineups put right for its new hitters and pitchers)
            for blk in sorted({where[k] for k in keys_a + keys_b}):
                self.repair_block(blk)
            blocks = self._blocks()  # (a staff list made longer or shorter moves everything after it)
        if self.rosters:  # (no season: no trading blocks, no trade log)
            self.save["rosters"] = {i: self.roster(i) for i in range(30)}
            self.changed.append("trade: " + ", ".join(self.name(k) for k in keys_a) + " for " +
                                ", ".join(self.name(k) for k in keys_b))
            return
        for club, gone in ((a, keys_a), (b, keys_b)):  # (off the trading block he was on)
            t = blocks[club + 1] - 45
            on = [k for k in struct.unpack_from("<3I", x, t + 1) if k and k not in gone]
            struct.pack_into("<3I", x, t + 1, *(on + [0, 0, 0])[:3])
        # the game's log: the newest last, the oldest dropped when it holds 30
        w = self._wire_at()
        tc = struct.unpack_from("<I", x, w)[0]
        games = self.save.get("games") or []
        played = [g["day"] for g in games if g["played"]]
        today = max(played) if played else (min(g["day"] for g in games) - 1 if games else 0)
        rec = bytearray(42)
        for s, club, keys in ((0, a, keys_a), (20, b, keys_b)):
            struct.pack_into("<3I", rec, s, *(list(keys) + [0, 0, 0])[:3])
            rec[s + 12] = len(keys)
            struct.pack_into("<I", rec, s + 16, franchise_keys[club])
        struct.pack_into("<H", rec, 40, today)
        if tc >= 30:
            x[w + 12:w + 12 + 42 * 29] = x[w + 12 + 42:w + 12 + 42 * 30]
            tc = 29
        x[w + 12 + 42 * tc:w + 12 + 42 * (tc + 1)] = rec
        struct.pack_into("<I", x, w, tc + 1)
        self.changed.append("trade: " + ", ".join(self.name(k) for k in keys_a) + " for " +
                            ", ".join(self.name(k) for k in keys_b))

    # ---- ratings as a spreadsheet ----------------------------------------------------------------------------------
    CSV_PITCH = ("Stamina", "Fastball control", "Fastball velocity")

    def _csv_rows(self):
        """{key: {column: value}}: the values the CSV has, from the save's own tables (as ratings() gives them; a
        roster save's from ratings() and pitches() themselves)"""
        s = self.save
        out = {}
        if self.rosters:
            for k in s["names"]:
                try:
                    row = {RATING_NAMES[n]: v for n, v in self.ratings(k).items()}
                except EditError:
                    continue
                p = self.pitches(k) if self.positions(k)[0] in PITCHER else None
                if p:
                    row.update(zip(self.CSV_PITCH, (p["stamina"], p["fastball"]["control"], p["fastball"]["velocity"])))
                out[k] = row
            return out
        for k in s["names"]:
            if k not in s["ratings"] or k not in s["fielding"]:
                continue
            vals = list(s["ratings"][k]) + [s["speeds"].get(k, 0)] + list(s["fielding"][k])
            row = dict(zip(RATING_NAMES.values(), vals))
            p = s["pitch_ratings"].get(k)
            if p:
                row.update(zip(self.CSV_PITCH, (p["stamina"], p["fb"][0], p["fb"][1])))
            out[k] = row
        return out

    def export_csv(self, path, club=None):
        """every player's ratings to path (club(franchise index): a club's name, for the Club column)"""
        import csv
        s = self.save
        on = {k: i for i, ks in s["rosters"].items() for k in ks}
        cols = ["Key", "Name", "Club", "Position"] + list(RATING_NAMES.values()) + list(self.CSV_PITCH)
        rows = self._csv_rows()
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(cols)
            for k in sorted(rows, key=lambda k: (on.get(k, 99), s["names"][k])):
                code = s["pos_codes"].get(k) if "pos_codes" in s else self.positions(k)[0]
                w.writerow([f"{k:08X}", s["names"][k], (club(on[k]) if club else on[k] + 1) if k in on else "",
                            PRIMARY.get(code, "")] + [rows[k].get(c, "") for c in cols[4:]])
        return len(rows)

    def import_csv(self, path):
        """the ratings in a CSV like export_csv's, for the rows that differ from the save: (players changed, notes
        on rows it couldn't use). A blank cell leaves that rating as it is; Key finds the player, else Name (one
        player by that name)"""
        import csv
        have = self._csv_rows()
        by_name = {}
        for k, n in self.save["names"].items():
            by_name.setdefault(n.lower(), []).append(k)
        changed, notes = 0, []
        with open(path, "rb") as f:
            raw = f.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:  # (Excel's plain "CSV", with an accented name in it)
            text = raw.decode("cp1252", "replace")
        head = text.split("\n", 1)[0]
        with io.StringIO(text, newline="") as f:  # (Excel writes ; between the cells where , is the decimal point)
            rd = csv.DictReader(f, delimiter=max(",;\t", key=head.count))
            if not {c.strip() for c in rd.fieldnames or [] if c} & {"Key", "Name"}:
                raise EditError("that file isn't an exported ratings list (it has no Key or Name column)")
            for line, row in enumerate(rd, start=2):
                row = {c.strip(): (v or "").strip() for c, v in row.items() if c}
                k = None
                try:
                    k = int(row.get("Key", ""), 16) if row.get("Key") else None
                except ValueError:
                    pass
                if k not in have:
                    ks = [x for x in by_name.get(row.get("Name", "").lower(), []) if x in have]
                    if len(ks) != 1:
                        notes.append(f"row {line}: {row.get('Name') or '(no name)'}: " +
                                     ("more than one player by that name: give his Key" if ks else "not in this save"))
                        continue
                    k = ks[0]
                new = {}
                for c in list(RATING_NAMES.values()) + list(self.CSV_PITCH):
                    v = row.get(c, "")
                    if v == "":
                        continue
                    try:
                        v = int(float(v))
                    except (ValueError, OverflowError):
                        notes.append(f"row {line}: {c} isn't a number")
                        break
                    top = TOP_FASTBALL if c == "Fastball velocity" else 100
                    if not 0 <= v <= top:
                        notes.append(f"row {line}: {c} is 0 to {top}")
                        break
                    if c in have[k]:
                        new[c] = v
                else:
                    if all(have[k].get(c) == v for c, v in new.items()):
                        continue
                    names = {v: n for n, v in RATING_NAMES.items()}
                    rat = {names[c]: v for c, v in new.items() if c in names and have[k][c] != v}
                    if rat:
                        self.set_ratings(k, **rat)
                    pit = [new.get(c, have[k].get(c)) for c in self.CSV_PITCH]
                    if any(new.get(c, have[k].get(c)) != have[k].get(c) for c in self.CSV_PITCH) and None not in pit:
                        self.set_pitching(k, *pit)
                    changed += 1
        if changed:
            self.changed.append(f"ratings from a spreadsheet: {changed} player{'s' if changed != 1 else ''}")
        return changed, notes

    # ---- names ----------------------------------------------------------------------------------------------------
    # his first and last name: record bytes 8-19 and 20-35 as the layout reads it, Latin-1 with a 0 after (11 and 15
    # letters at most). The key stays: a name isn't where the game finds him
    def set_name(self, k, first, last):
        first, last = first.strip(), last.strip()
        if not last:
            raise EditError("he needs a last name")
        for part, most in ((first, 11), (last, 15)):
            if len(part) > most:
                raise EditError(f"\"{part}\" is too long: a first name has 11 letters at most, a last name 15")
            if any(c in ",;" or ord(c) < 32 or ord(c) > 255 for c in part):
                raise EditError(f"\"{part}\" has a letter the game can't show")
        o, r = _record(self.x, self._row(k))
        old = self.name(k)
        r[8:20] = first.encode("latin-1").ljust(12, b"\0")
        r[20:36] = last.encode("latin-1").ljust(16, b"\0")
        self.x[o:o + 60] = bytes(r[36:] + r[:36])
        self.save["names"][k] = f"{first} {last}".strip()
        self.changed.append(f"{old} renamed {self.save['names'][k]}")

    def first_last(self, k):
        r = _record(self.x, self._row(k))[1]
        return tuple(bytes(r[a:b]).split(b"\0")[0].decode("latin-1") for a, b in ((8, 20), (20, 36)))

    # ---- free agents ----------------------------------------------------------------------------------------------
    # A free agent: a named player on no team and no disabled list (the nameless ones are the game's spares). Signing
    # one puts him in the roster slot of a player the club lets go, as a trade does (the lineups and pitching rings
    # name slots, and a club's lists stay their length): a hitter for a hitter, a pitcher for a pitcher. In a dynasty
    # he gets a contract, the one let go has none, and the signing goes into the game's log of roster moves (60 x 10
    # B: key, the club's key, u16 day), as the game's do
    def free_agents(self):
        placed = self.save["placed"]
        return sorted((k for k in self.save["names"] if k not in placed and k not in self.save.get("listed", {})
                       and self.name(k) != "Default Default"  # (a blank record some saves have a name in)
                       and self._rows().get(k, 3250) < 3250), key=lambda k: self.name(k))

    def sign(self, k, club, release, pay=None, years=None, franchise_keys=None):
        if k not in self.free_agents():
            raise EditError(f"{self.name(k)} isn't a free agent")
        if not 0 <= club < 30:
            raise EditError("pick a big-league club")
        r = self.roster(club)
        if release not in r:
            raise EditError(f"{self.name(release)} isn't on that club's 25")
        pit = lambda k_: self.positions(k_)[0] in PITCHER
        if pit(k) != pit(release):
            raise EditError("a hitter takes a hitter's place and a pitcher a pitcher's (he takes the roster spot, and "
                            "with it the lineup or rotation place)")
        if not self.rosters and not (pay and years):
            raise EditError("give him a contract: pay and years")
        o = self._blocks()[club]
        x = self.x
        slot = list(struct.unpack_from("<25I", x, o + 192)).index(release)
        struct.pack_into("<I", x, o + 192 + 4 * slot, k)
        n = struct.unpack_from("<I", x, o + 292)[0]
        for i in range(min(n, 64)):
            if struct.unpack_from("<I", x, o + 300 + 4 * i)[0] == release:
                struct.pack_into("<I", x, o + 300 + 4 * i, k)
        self.save["placed"][k] = self.save["placed"].pop(release)
        self.save["rosters"][club] = self.roster(club)
        if not self.rosters:
            ro, rr = _record(self.x, self._row(release))
            _set_fields(rr, f18=0, f19=0)  # (let go: a free agent, no contract)
            self.x[ro:ro + 60] = bytes(rr[36:] + rr[:36])
            self.save["contracts"].pop(release, None)
            self.set_contract(k, pay, years)
            self.changed.pop()
            self.save["contracts"][k] = (round(pay / 100_000) * 100_000, years)
            t = self._blocks()[club + 1] - 45  # (off the trading block, if he was on it)
            on = [k_ for k_ in struct.unpack_from("<3I", x, t + 1) if k_ and k_ != release]
            struct.pack_into("<3I", x, t + 1, *(on + [0, 0, 0])[:3])
            self._log_move(k, franchise_keys[club] if franchise_keys else self.team_keys()[club])
        self.changed.append(f"{self.name(k)} signed, {self.name(release)} let go" +
                            (f" ({'$%.1fM' % (round(pay / 100_000) / 10)} x {years})" if pay and years else ""))

    # ---- details (DETAILS) ------------------------------------------------------------------------------------------
    def _detail_spans(self, k):
        """{where: (offset, length)} of his record, his two table rows and (a pitcher) his pitching record"""
        row = self._row(k)
        o, _ = _record(self.x, row)
        out = {"rec": (o, 60), "L": (self._tg()[9] + 4 + 16 * row, 16), "R": (self._tg()[10] + 4 + 16 * row, 16)}
        at = self._prows().get(k)
        if at is not None and self.positions(k)[0] in PITCHER:
            out["pit"] = (at, 24)
        return out

    def details(self, k):
        sp = self._detail_spans(k)
        vals = {w: int.from_bytes(self.x[o:o + n], "little") for w, (o, n) in sp.items()}
        out = {}
        for name, _, where, bit, width, kind in DETAILS:
            if where not in vals:
                continue
            v = (vals[where] >> bit) & ((1 << width) - 1)
            out[name] = movement_shown(v) if kind == "r" else bool(v) if kind == "b" else v
        return out

    def set_details(self, k, **values):
        have = self.details(k)
        new = dict(have)
        for name, v in values.items():
            if name not in DETAIL or name not in have:
                raise EditError(f"{name}: not a detail this player has")
            _, label, where, bit, width, kind = DETAIL[name]
            v = bool(v) if kind == "b" else int(v)
            top = 100 if kind in ("r", "%") else (len(NAMED[name]) if mod06(name) else OWN[name]) - 1 if name in NAMED else (1 << width) - 1
            if not 0 <= v <= top and v != have[name]:
                raise EditError(f"{label}: {v} is out of range (0-{top})")
            new[name] = v
        for h in ("L", "R"):
            for group in SPRAY:
                if any(new[f"{p}_{h}"] != have[f"{p}_{h}"] for p in group):
                    total = sum(new[f"{p}_{h}"] for p in group)
                    if total != 100:
                        labels = ", ".join(DETAIL[f"{p}_{h}"][1].split(" (")[0] for p in group)
                        raise EditError(f"{labels} add up to {total}%: they have to make 100%")
        sp = self._detail_spans(k)
        vals = {w: int.from_bytes(self.x[o:o + n], "little") for w, (o, n) in sp.items()}
        for name, v in new.items():
            if v == have[name]:
                continue
            _, label, where, bit, width, kind = DETAIL[name]
            raw = movement_kept(v) if kind == "r" else int(v)
            mask = ((1 << width) - 1) << bit
            vals[where] = (vals[where] & ~mask) | (raw << bit)
        for w, (o, n) in sp.items():
            self.x[o:o + n] = vals[w].to_bytes(n, "little")
        changed = [DETAIL[n][1] for n in new if new[n] != have[n]]
        if changed:
            self.changed.append(f"{self.name(k)}: " + ", ".join(changed[:4]) + (" ..." if len(changed) > 4 else "")
                                + " set")

    # ---- lineups and the pitching staff ------------------------------------------------------------------------
    # A roster block opens with four 48-byte lineups (vs RHP with DH, vs RHP without, vs LHP with, vs LHP without):
    # bytes 0-9 the roster slot playing each position (P C 1B 2B 3B SS LF CF RF DH; 255 none: no DH without it),
    # 10-11 55 BB, 12-47 nine i32 positions in batting order. Without the DH the pitcher bats, his slot the one in
    # byte 0 (the day's starter, left as it is). After the second key list come the five roles (SP LR MR SU CP),
    # each a fixed array of 5, 3, 4, 2 and 1 slots (the active ones first, then 0s), a u32 count, a u32 (the
    # starters': 2 in a dynasty, the rotation's next turn perhaps; kept) and count slots. A count is the role's
    # length in the save, so a role is refilled with others, never made longer or shorter.
    # (MVP-Roster-Toolkit-Native's FORMAT-REFERENCE; the Royals' in a roster save and in the 2009 dynasty)
    # ---- teams: which club a roster block is, and its organization ------------------------------------------------
    # The blocks are in the team records' physical order (the toolkit's FORMAT-REFERENCE): the team directory (u32
    # 126, u32 126, 126 x (key, index, index), its first such run in the save) names block i's team. Checked: the
    # Angels 0, Royals 7, AL and NL All-Stars 30-31, the River Cats (AAA, Athletics) 60, in a roster save and the 2009
    # dynasty; every real team's block holds mostly the players the database puts on it.
    def team_keys(self):
        if "_teams_" not in self.__dict__:
            x = self.x
            for a in range(0, 0x40000):
                if struct.unpack_from("<II", x, a) != (126, 126):
                    continue
                phys = {}
                for i in range(126):
                    k, idx, rep = struct.unpack_from("<III", x, a + 8 + 12 * i)
                    if idx == rep and idx < 126:
                        phys[idx] = k
                if len(phys) == 126:
                    self._teams_ = [phys[i] for i in range(126)]
                    break
            else:
                raise EditError("this save's team list isn't where it should be")
        return self._teams_

    def farm(self, club, db):
        """the blocks of big-league club club's farm teams (db: news05.Database, for the organizations)"""
        teams = self.team_keys()
        org = teams[club]
        return [i for i, t in enumerate(teams) if i >= 30 and db.org_of.get(t) == org and t != org]

    def call_up(self, club, up, down, db):
        """a farm player (up) to the big-league club, in the slot of one sent down (down), who takes his place on the
        farm team: a hitter for a hitter, a pitcher for a pitcher (the slots carry the lineup and staff places). In a
        dynasty both go into the game's log of roster moves, as its own call-ups do"""
        if not 0 <= club < 30:
            raise EditError("pick a big-league club")
        if down not in self.roster(club):
            raise EditError(f"{self.name(down)} isn't on the club's 25")
        farm = next((i for i in self.farm(club, db) if up in self.roster(i)), None)
        if farm is None:
            raise EditError(f"{self.name(up)} isn't on one of the club's farm teams")
        pit = lambda k: self.positions(k)[0] in PITCHER
        if pit(up) != pit(down):
            raise EditError("a hitter comes up for a hitter and a pitcher for a pitcher (he takes the roster spot, "
                            "and with it the lineup or staff place)")
        bl = self._blocks()
        for blk, out_, in_ in ((club, down, up), (farm, up, down)):
            o = bl[blk]
            slot = list(struct.unpack_from("<25I", self.x, o + 192)).index(out_)
            struct.pack_into("<I", self.x, o + 192 + 4 * slot, in_)
            n = struct.unpack_from("<I", self.x, o + 292)[0]
            for i in range(min(n, 64)):
                if struct.unpack_from("<I", self.x, o + 300 + 4 * i)[0] == out_:
                    struct.pack_into("<I", self.x, o + 300 + 4 * i, in_)
        self.save["placed"][up], self.save["placed"][down] = club, farm
        if club in self.save["rosters"]:
            self.save["rosters"][club] = self.roster(club)
        if not self.rosters:
            teams = self.team_keys()
            for k, t in ((up, teams[club]), (down, teams[farm])):
                self._log_move(k, t)
        t = self.team_keys()[farm]
        self.changed.append(f"{self.name(up)} called up, {self.name(down)} sent down to {db.club(t)}"
                            + (f" ({db.levels[t]})" if db.levels.get(t) else ""))

    def _log_move(self, k, team):
        """into the game's log of its last 60 roster moves (3.5: key, team key, u16 day), the oldest dropped"""
        x = self.x
        w = self._wire_at()
        mc = struct.unpack_from("<I", x, w + 4)[0]
        games = self.save.get("games") or []
        played = [g["day"] for g in games if g["played"]]
        today = max(played) if played else (min(g["day"] for g in games) - 1 if games else 0)
        base = w + 1272
        if mc >= 60:
            x[base:base + 590] = x[base + 10:base + 600]
            mc = 59
        struct.pack_into("<IIH", x, base + 10 * mc, k, team, today)
        struct.pack_into("<I", x, w + 4, mc + 1)

    def _lineup_at(self, club):
        o = self._blocks()[club]
        n = struct.unpack_from("<I", self.x, o + 292)[0]
        roles, p = {}, o + 300 + 4 * n
        for role, cap in zip(ROLES, (5, 3, 4, 2, 1)):
            c = struct.unpack_from("<I", self.x, p + cap)[0]
            roles[role] = (p, cap, c)
            p += cap + 8 + c
        return o, roles

    def lineups(self, club):
        o, roles = self._lineup_at(club)
        x = self.x
        keys = list(struct.unpack_from("<25I", x, o + 192))
        out = []
        for i in range(4):
            b = o + 48 * i
            slots = list(x[b:b + 10])
            order = struct.unpack_from("<9i", x, b + 12)
            out.append([(keys[slots[p]] if 0 <= p < 10 and slots[p] < 25 else None, LINE_POS[p] if 0 <= p < 10 else "?")
                        for p in order])
        staff = {}
        for role, (p, cap, c) in roles.items():
            act = x[p + cap + 8:p + cap + 8 + c]
            staff[role] = [keys[s] for s in act if s < 25]
        return dict(keys=keys, lineups=out, roles=staff, next=self.next_starter(club))

    def next_starter(self, club):
        """which of the rotation (0 = the first SP in lineups()["roles"]) starts the club's next game: the u32 after
        the starters' count, one on a game (checked in four saves of one dynasty: it moves one a game for all 30 clubs,
        and is games played + 1, mod 5, in every season but a spot start's)"""
        _, roles = self._lineup_at(club)
        p, cap, c = roles["SP"]
        n = struct.unpack_from("<I", self.x, p + cap + 4)[0]
        return n if n < max(c, 1) else 0

    def set_next_starter(self, club, slot):
        """the rotation's slot (0-4) that starts the next game; the game goes on in order from there"""
        _, roles = self._lineup_at(club)
        p, cap, c = roles["SP"]
        if not 0 <= slot < c:
            raise EditError(f"the rotation has {c} starters")
        if slot != self.next_starter(club):
            struct.pack_into("<I", self.x, p + cap + 4, slot)
            k = self.lineups(club)["roles"]["SP"][slot]
            self.changed.append(f"next starter: {self.name(k)}")

    def set_lineup(self, club, which, order):
        """which: 0-3 (LINEUPS); order: nine (key, position) in batting order, positions as LINE_POS names. With the
        DH, nine hitters at C ... DH; without, eight at C ... RF and the pitcher (key None, "P") where he bats"""
        if not 0 <= which < 4:
            raise EditError("pick a lineup")
        o, _ = self._lineup_at(club)
        x = self.x
        keys = list(struct.unpack_from("<25I", x, o + 192))
        dh = which in (0, 2)
        want = set(LINE_POS[1:]) if dh else set(LINE_POS[:9])
        if len(order) != 9 or {p for _, p in order} != want:
            raise EditError("each position once: " + ("C, 1B, 2B, 3B, SS, LF, CF, RF and DH" if dh else
                                                       "C, 1B, 2B, 3B, SS, LF, CF, RF and the pitcher"))
        hitters = [k for k, p in order if p != "P"]
        if len(set(hitters)) != len(hitters):
            raise EditError("a player can be in the lineup once")
        for k in hitters:
            if k not in keys:
                raise EditError(f"{self.name(k)} isn't on the club's 25")
            if self.positions(k)[0] in PITCHER:
                raise EditError(f"{self.name(k)} is a pitcher: the pitcher bats only without the DH")
        b = o + 48 * which
        slots = list(x[b:b + 10])
        for k, p in order:
            if p != "P":
                slots[LINE_POS.index(p)] = keys.index(k)
        if not dh:
            slots[9] = 255
        x[b:b + 10] = bytes(slots)
        struct.pack_into("<9i", x, b + 12, *[LINE_POS.index(p) for _, p in order])
        self.changed.append(f"lineup {LINEUPS[which].lower()} set")

    def set_roles(self, club, roles):
        """roles: {role: [keys]}: the club's pitching staff. Five starters and a closer, the long relief (1 to 3),
        middle relief (1 to 4) and setup (1 or 2) as wanted: the role lists change length as they need
        to (the save's later bytes move, as after a trade). Pitchers on its 25, each in one role at most; a pitcher
        left out has no role (the game's saves have some)."""
        o, at = self._lineup_at(club)
        x = self.x
        keys = list(struct.unpack_from("<25I", x, o + 192))
        seen = []
        for role, cap in zip(ROLES, self.ROLE_CAPS):
            ks = roles.get(role, [])
            if role == "SP" and len(ks) != 5:
                raise EditError("the rotation takes five starters")
            if role == "CP" and len(ks) != 1:
                raise EditError("the staff takes one closer")
            if role in ("LR", "MR", "SU") and not ks:  # (the game's staffs always have one in each: 930 checked)
                raise EditError(f"{ROLE_NAMES[role]} needs at least one pitcher")
            if len(ks) > cap:
                raise EditError(f"{ROLE_NAMES[role]}: room for {cap}")
            for k in ks:
                if k not in keys:
                    raise EditError(f"{self.name(k)} isn't on the club's 25")
                if self.positions(k)[0] not in PITCHER:
                    raise EditError(f"{self.name(k)} isn't a pitcher")
            seen += ks
        if len(set(seen)) != len(seen):
            raise EditError("a pitcher can have one role")
        self._write_roles(club, {r: [keys.index(k) for k in roles.get(r, [])] for r in ROLES})
        self.changed.append("pitching staff set")

    def _write_roles(self, blk, slots):
        """a roster block's five role lists rewritten from {role: [slot numbers]} (their lengths as given; the
        SP's next starter kept, within the rotation)"""
        o, at = self._lineup_at(blk)
        x = self.x
        p0 = at["SP"][0]
        q = at["CP"][0] + at["CP"][1] + 8 + at["CP"][2]
        area = bytearray()
        for r, cap in zip(ROLES, self.ROLE_CAPS):
            p, cap_, c = at[r]
            sl = list(slots.get(r, []))
            nxt = struct.unpack_from("<I", x, p + cap + 4)[0]
            if r == "SP" and sl:
                nxt = min(nxt, len(sl) - 1)
            area += bytes((sl + [0] * cap)[:cap]) + struct.pack("<II", len(sl), nxt) + bytes(sl)
        if bytes(area) != bytes(x[p0:q]):
            self._splice(p0, q - p0, area)

    def _year(self):
        """the save's season (its first game's year; this year if it can't tell). A roster save has no date: the year
        its big-leaguers' birth dates fit, half of them born 30 years before it or earlier (2005 for the game's own)"""
        if self.rosters:
            if "_ry_" not in self.__dict__:
                ys = sorted(b.year for ks in self.save["rosters"].values() for k in ks
                            for b in (self.info(k)["born"],) if b)
                self._ry_ = ys[len(ys) // 2] + 30 if ys else datetime.date.today().year
            return self._ry_
        try:
            import news05 as N
            games = self.save.get("games") or []
            return N.day(min(g["day"] for g in games)).year if games else datetime.date.today().year
        except Exception:
            return datetime.date.today().year

    def injury(self, k):
        """(kind, days left), or None: healthy"""
        f = _fields(_record(self.x, self._row(k))[1])
        return (f["f1E"], f["f1F"]) if f["f1F"] else None

    def set_injury_days(self, k, days):
        """the days left on his injury (f1F, 8 bits), 1-255; 0 is heal() (f1E, what it is, cleared too)"""
        inj = self.injury(k)
        if not inj:
            raise EditError(f"{self.name(k)} isn't hurt")
        if not 0 <= days <= 255:
            raise EditError("the days left are 0 to 255")
        if days == inj[1]:
            return
        o, r = _record(self.x, self._row(k))
        _set_fields(r, f1E=inj[0] if days else 0, f1F=days)
        self.x[o:o + 60] = bytes(r[36:] + r[:36])
        sus = inj[0] == SUSPENSION
        self.changed.append(f"{self.name(k)}: " + (
            f"{days} day{'s' if days != 1 else ''} left on his {'suspension' if sus else 'injury'}" if days
            else "suspension lifted" if sus else "healed"))

    def status(self, k):
        """the role he expects, the Current Contract screen's status: dict(level "MLB" ... "A", role ("Indispensable"
        ... "Backup" for a hitter, "Ace" ... "Relief" for a pitcher), pitcher, code: f32, FORMAT_NOTES "Player mood")"""
        v = _fields(_record(self.x, self._row(k))[1])["f32"]
        pit = self.positions(k)[0] in PITCHER
        names = STATUS_PIT if pit else STATUS_HIT
        q, r = divmod(v, len(names))
        return dict(level=LEVELS[q] if q < len(LEVELS) else "?", role=names[r], pitcher=pit, code=v)

    def set_status(self, k, level, role):
        """the role he expects: level one of LEVELS, role one of STATUS_HIT (a hitter) or STATUS_PIT (a pitcher)"""
        pit = self.positions(k)[0] in PITCHER
        names = STATUS_PIT if pit else STATUS_HIT
        if level not in LEVELS or role not in names:
            raise EditError(f"a {'pitcher' if pit else 'hitter'}'s status is one of " + ", ".join(names))
        code = LEVELS.index(level) * len(names) + names.index(role)
        if code == self.status(k)["code"]:
            return
        o, r = _record(self.x, self._row(k))
        _set_fields(r, f32=code)
        self.x[o:o + 60] = bytes(r[36:] + r[:36])
        self.changed.append(f"{self.name(k)}: status {level} {role}")

    def chemistry(self, club, hitters=100, pitchers=100, closers=0.2):
        """(the club's team chemistry 0-100, {key: happiness}) as the game works it out (N.chemistry) from its 25;
        None outside a season"""
        moods = {}
        for k in self.roster(club):
            if not k or k == 0xFFFFFFFF:
                continue
            r = self.playing_time(k, hitters, pitchers, closers)
            if r is None:
                return None
            moods[k] = r["happy"]
        stars = self.save.get("stars") or {}
        return N.chemistry([(h, stars.get(k, 0)) for k, h in moods.items()]), moods

    def energy(self, k):
        """his energy level 0-100 (the record's field 0x1D, playerattrib_energylevel: the player attributes' names,
        last first, are the record's fields in order); 100 rested. Every player has one: an everyday player's runs
        low (91-94 in a season, a catcher's lower), a bench player's stays 100"""
        return _fields(_record(self.x, self._row(k))[1])["f1D"]

    def deal_feelings(self, k):
        """how he felt about his deal when he signed it (f34 pay, f35 years, f36 role: N.contract_part), and its
        points out of 25"""
        f = _fields(_record(self.x, self._row(k))[1])
        return dict(pay=f["f34"], years=f["f35"], role=f["f36"], points=N.contract_part(f["f34"], f["f35"], f["f36"]))

    def set_deal_feelings(self, k, pay=2, years=2, role=2):
        """as if he got what he asked for: pay 2 (0 at or under his least, 1 between), years 2 (0 fewer), role 2 (the
        one he'd take; 3-4 bigger, 0-1 smaller): his contract part 23 of 25 by default"""
        if pay not in (0, 1, 2) or years not in (0, 2) or role not in range(5):
            raise EditError("pay 0-2, years 0 or 2, role 0-4")
        old = self.deal_feelings(k)
        if (old["pay"], old["years"], old["role"]) == (pay, years, role):
            return
        o, r = _record(self.x, self._row(k))
        _set_fields(r, f34=pay, f35=years, f36=role)
        self.x[o:o + 60] = bytes(r[36:] + r[:36])
        self.changed.append(f"{self.name(k)}: happy with his deal" if (pay, years, role) == (2, 2, 2) else
                            f"{self.name(k)}: how he feels about his deal set")

    def _today(self):
        if self.rosters:
            return (datetime.date(self._year(), 4, 1) - BORN_1).days + 1
        games = self.save.get("games") or []
        played = [g["day"] for g in games if g["played"]]
        return max(played) if played else (min(g["day"] for g in games) - 1 if games else 0)

    def past_deadline(self):
        """the trade deadline's date when today is past it with regular season games still to play (July 31, as
        League News has it), else None"""
        import datetime
        games = self.save.get("games") or [] if not self.rosters else []
        if not games or all(g["played"] for g in games):
            return None
        if not (self.options() or {}).get("trade_deadline", True):  # (the dynasty's Trade Deadline setting off)
            return None
        d = N.day(self._today())
        dl = datetime.date(d.year, *N.DEADLINE)
        return dl if d > dl else None

    def tier(self, club):
        """big-league club 0-29's payroll tier, 0 (biggest) to 5 (the team record's team_tier_payroll)"""
        return (struct.unpack_from("<I", self.x, TEAMS_AT + 60 * club + 12)[0] >> 26) & 7

    def _trade_facts(self, k):
        """(value, pay step, age, star, injured): what a club's judgment of him in a trade goes by"""
        cache = self.__dict__.setdefault("_tf_", {})
        if k not in cache:
            r = _record(self.x, self._row(k))[1]
            f = _fields(r)
            b = (int.from_bytes(r, "little") >> 304) & 0x7FFF
            today = self._today()
            a = self.asking(k)
            cache[k] = (a["value"] if a else 0, f["f18"], (today - b) // 365 if b and today else 27, f["f16"],
                        bool(f["f1E"]))
        return cache[k]

    def worth(self, k, tier):
        v, pay, age, star, _ = self._trade_facts(k)
        return N.trade_value(v, pay, age, star, tier)

    def cpu_view(self, club, gets, gives):
        """how big-league club 0-29, as the CPU, would judge a trade offered to it (N.cpu_takes_trade, the game's
        own with Fair Trades on): it gets the keys gets and gives the keys gives. Adds each player's worth
        {key: worth}"""
        tier = self.tier(club)
        block = set(N._trade_blocks(bytes(self.x)).get(club, []))
        one = lambda k: dict(key=k, worth=self.worth(k, tier), on_block=k in block, injured=self._trade_facts(k)[4])
        g, v = [one(k) for k in gets], [one(k) for k in gives]
        out = N.cpu_takes_trade(g, v)
        out["worth"] = {p["key"]: p["worth"] for p in g + v}
        out["tier"] = tier
        return out

    def find_trades(self, you, them, give=(), want=(), db=None, pool="any", limit=8):
        """Trades club them (the CPU) would take (cpu_view) that start from the players you'd give (give, from club
        you's organization) and the ones you want (want, from them's), filled in with others, three a side at most
        and the same number each way. pool: "any",
        "mlb" (only big-leaguers added) or "prospects" (only farm players added). The best for you first: the most
        on-field value (the players' 0-1 values) gained, then the fewest players: [dict(give, want, gain, loss
        (their trade worths), net (the values you gain))]"""
        import itertools
        give, want = list(give), list(want)
        if not give and not want:
            raise EditError("pick at least one player to give or to get")
        oa, ob = self.org_blocks(you, db), self.org_blocks(them, db)
        if any(k not in oa for k in give) or any(k not in ob for k in want):
            raise EditError("a player picked isn't in that club's organization")
        tb = self.tier(them)
        block = set(N._trade_blocks(bytes(self.x)).get(them, []))
        pit = lambda k: self.positions(k)[0] in PITCHER
        ok_pool = lambda blk: pool == "any" or (blk < 30) == (pool == "mlb")
        cand = {}
        for side, org, chosen in (("give", oa, give), ("want", ob, want)):
            ks = [k for k, blk in org.items() if k not in chosen and ok_pool(blk) and not self._trade_facts(k)[4]]
            cand[side] = {t: [k for k in ks if pit(k) == t] for t in (False, True)}
        cB = {k: self.worth(k, tb) for side in cand.values() for ks in side.values() for k in ks}
        cB.update({k: self.worth(k, tb) for k in give + want})
        q = {k: self._trade_facts(k)[0] for k in cB}  # (his 0-1 value: what he's worth on the field)
        if len(give) > 3 or len(want) > 3:
            raise EditError("that's more than three players a side")
        found = {}
        # (any mix of hitters and pitchers, as the game's trades: each roster kept whole)
        where = {**oa, **ob}
        counts = self._block_counts(set(where.values()))
        pos_ = {k: self.positions(k)[0] for k in where}
        posf = pos_.__getitem__
        pit = lambda k: pos_[k] in PITCHER
        every = {side: cand[side][False] + cand[side][True] for side in cand}

        def fills_any(side, base, n, key):
            ks = sorted(every[side], key=key)[:36]
            out = [tuple(base) + x for x in itertools.combinations(ks, n - len(base))]
            out.sort(key=lambda t: sum(key(k) for k in t))
            return out[:150]
        for n in range(max(len(give), len(want), 1), 4):
            gs = [(G, sum(cB[k] for k in G), max(cB[k] for k in G), sum(q[k] for k in G))
                  for G in fills_any("give", give, n, lambda k: q[k] - cB[k])]
            ws = [(W, sum(cB[k] - (0.05 if k in block else 0) for k in W), max(cB[k] for k in W),
                   sum(q[k] for k in W)) for W in fills_any("want", want, n, lambda k: cB[k] - q[k])]
            for G, gain, best_in, qg in gs:
                for W, loss, best_out, qw in ws:
                    if gain - loss <= -0.03 or (n > 1 and best_out > best_in + 0.1):
                        continue
                    if sum(map(pit, G)) != sum(map(pit, W)) and \
                            self._mix_problem(self._pairs(list(G), list(W), where, posf), where, counts, posf):
                        continue
                    found[(frozenset(G), frozenset(W))] = dict(give=list(G), want=list(W), gain=gain,
                                                               loss=loss, net=qw - qg)
        res = sorted(found.values(), key=lambda t: (-t["net"], len(t["give"])))
        out, seen = [], {}
        for t in res:  # (a little variety: the same added player in at most two of the options shown)
            added = [k for k in t["give"] + t["want"] if k not in give and k not in want]
            if any(seen.get(k, 0) >= 2 for k in added):
                continue
            for k in added:
                seen[k] = seen.get(k, 0) + 1
            out.append(t)
            if len(out) >= limit:
                break
        return out

    def owner_books(self):
        """an owner mode's money (owner05.books) and the owner's name; None in another kind of save"""
        if not self.owner:
            return None
        import owner05 as OW
        out = OW.books(self.owner[0])
        out["name"] = OW.owner_name(self.owner[1])
        return out

    def asking(self, k):
        """what he'd ask for if his contract were talked now (N.contract_ask): dict(ask, least (lowest, highest),
        price, value). Only the money: the years and the role he'd want come from a table the save doesn't have"""
        f = _fields(_record(self.x, self._row(k))[1])
        code = f["f05"]
        hit = pit = None
        if code in PITCHER:
            p = self.pitches(k)
            if p is None:
                return None
            rest = []
            for q in p["pitches"]:
                if q is None:
                    break  # (the game stops at the first empty slot)
                rest.append((q["movement"], q["control"]))
            pit = dict(stamina=p["stamina"], fb_control=p["fastball"]["control"],
                       fb_velocity=p["fastball"]["velocity"], pitches=rest)
        else:
            r = self.ratings(k)
            hit = {n: r[n] for n in ("contact_l", "power_l", "contact_r", "power_r", "speed")}
            hit.update(arm=f["f0E"], accuracy=f["f0F"], fielding=f["f10"])
        value = N.contract_value(code, f["f16"], hit, pit)
        out = N.contract_ask(value, code, f["f18"], bool(f["f19"]), f["f1B"])
        out["value"] = value
        return out

    def personality(self, k):
        """his kind, 0-3 (f1B): how his happiness weighs its four parts (N.MOOD_WEIGHTS, named N.PERSONALITIES)"""
        return _fields(_record(self.x, self._row(k))[1])["f1B"] & 3

    def set_personality(self, k, kind):
        if kind not in range(4):
            raise EditError("a personality is one of " + ", ".join(N.PERSONALITIES))
        if kind == self.personality(k):
            return
        o, r = _record(self.x, self._row(k))
        _set_fields(r, f1B=kind)
        self.x[o:o + 60] = bytes(r[36:] + r[:36])
        self.changed.append(f"{self.name(k)}: personality {N.PERSONALITIES[kind]}")

    def playing_time(self, k, hitters=100, pitchers=100, closers=0.2):
        """how the game sees him (N.player_mood): the role his playing time earns against the one he expects, and his
        happiness's four parts. hitters/pitchers/closers: the Dynasty Adjustments' choices. dict(games, expected,
        earned ("an Everyday player's"), use (his numbers, in words), score 0-24, feel, early (under 15 games), happy
        (0-100), parts {individual, team, role, contract}, shares (each part's weight), on_block, personality);
        None outside a big-league club or a season"""
        if self.rosters:
            return None
        m = N.player_mood(self.save, k, (hitters, pitchers, closers))
        if m is None:
            return None
        st = self.status(k)
        names = STATUS_PIT if m["pitcher"] else STATUS_HIT
        e_, games = m["earned"], m["games"]
        if not m["pitcher"]:
            use = f"{m['pa']:.1f} plate appearances a game"
        elif e_ <= 2:
            use = f"{m['starts']} start{'s' if m['starts'] != 1 else ''} in {games} games"
        elif e_ == 3:
            use = f"{m['chances']} save chance{'s' if m['chances'] != 1 else ''} in {games} games"
        else:
            use = f"{m['innings']} inning{'s' if m['innings'] != 1 else ''} in {games} games"
        score = m["score"]
        feel = "happy" if score >= 18 else "content" if score == 13 else "unhappy" if score == 8 else "very unhappy"
        # the role his playing time fits: "Everyday", "Ace", "less than Backup"
        return dict(games=games, expected=f"{st['level']} {st['role']}",
                    earned=names[e_] if e_ < len(names) else "less than " + names[-1], use=use,
                    score=score, feel=feel, early=games < 15, happy=m["happy"], parts=m["parts"],
                    shares=m["shares"], on_block=m["on_block"], personality=m["personality"])

    def heal(self, k):
        self.set_injury_days(k, 0)

    def set_pitching(self, k, stamina, control, velocity):
        """his stamina and his fastball's control and velocity, 0-100 each (Greinke's stamina and control are 100).
        His current stamina goes with it: full stays full, and it's never left above the rating (Greinke's 100 over a
        70 rating, 142% on the Edit Player screen, crashed the game when the day was simmed)"""
        at, v = self._bits(k)
        old, cur = (v >> 32) & 127, (v >> CURRENT) & 127
        cur = stamina if cur >= old else min(cur, stamina)
        v = (v & ~(127 << CURRENT)) | (cur << CURRENT)
        for p, val, what in ((32, stamina, "Stamina"), (45, control, "Fastball control"),
                             (52, velocity, "Fastball velocity")):
            top = TOP_FASTBALL if p == 52 else 100
            if not 0 <= val <= top:
                raise EditError(f"{what}: {val} is out of range (0-{top})")
            v = (v & ~(127 << p)) | (val << p)
        self.x[at:at + 24] = v.to_bytes(24, "little")
        self._note(k, ratings=True)
        self.changed.append(f"{self.name(k)}: stamina and fastball set")

    def note_edits(self, root):
        """the edits into League News' ledger ("edits": {key: dict(day, contract [pay, years], ratings day, position
        day)}), so it reads a contract set here as one already running, leaves the ratings changed here out of its
        scouting reports and doesn't report a position set here as a move (a ledger with only these in it when League
        News has none yet)"""
        eds = self.__dict__.get("edits")
        if not eds:
            return
        games = self.save.get("games") or []
        played = [g["day"] for g in games if g["played"]]
        today = max(played) if played else (min(g["day"] for g in games) - 1 if games else 0)
        try:
            led = N.read_ledger(root, self.save)
            book = led.setdefault("edits", {})
            for k, what in eds.items():
                e = book.setdefault(str(k), {})
                e["day"] = today
                if "contract" in what:
                    e["contract"] = what["contract"]
                if what.get("ratings"):
                    e["ratings"] = today
                if "position" in what:  # (as League News last saw him: not a move the game made, no story)
                    p, s = what["position"]
                    e["position"] = today
                    led.setdefault("positions", {})[str(k)] = p
                    if p not in PITCHER:
                        led.setdefault("seconds", {})[str(k)] = None if s == p else s
            N._write_ledger(led)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    # ---- writing --------------------------------------------------------------------------------------------
    def settle_stamina(self):
        """any pitcher whose current stamina is above his stamina rating (which the game never makes, and which crashed
        it) brought down to the rating: [names]"""
        x, out = bytes(self.x), []
        for k, at in _pitch_rows(x).items():
            v = int.from_bytes(x[at:at + 24], "little")
            st, cur = (v >> 32) & 127, (v >> CURRENT) & 127
            if cur > st:
                v = (v & ~(127 << CURRENT)) | (st << CURRENT)
                self.x[at:at + 24] = v.to_bytes(24, "little")
                out.append(self.name(k))
        return out

    def built(self, root=None):
        fixed = self.settle_stamina()
        ways = self.settle_breaks(root)
        if ways:  # (first in the list: the last is what the window says was done)
            self.changed.insert(0, "the way their pitches break put back: " + ", ".join(ways))
        if fixed:
            self.changed.insert(0, "current stamina brought down to the rating: " + ", ".join(fixed))
        return self.signed()

    def signed(self):
        """data.dat with the changes, signed"""
        if self.rosters:  # (signed as rosters05 signs the roster saves it writes, and read back)
            import rosters05 as R
            out = bytearray(self.file[:R.XBOX_HEAD]) + self.x
            out[:40] = R.signatures(out)
            try:
                if R.read(bytes(out)).body != bytes(self.x):
                    raise R.RosterError("it didn't read back the same")
            except R.RosterError as e:
                raise EditError(f"the changed roster save didn't check out ({e}); nothing written")
            return bytes(out)
        C, _ = S._lib()
        payload = bytes(self.x)
        if self.owner:
            import owner05 as OW
            try:
                payload = OW.join(payload, *self.owner, OW.XB_LEN)
            except OW.OwnerError as e:
                raise EditError(f"the owner mode didn't go back together ({e}); nothing written")
        out = C.build_xbox(self.file, dict(name=self.meta["name"], typ=self.meta["typ"], flags=self.meta["flags"],
                                           payload=payload))
        if not C.verify_xbox(out):
            raise EditError("the changed save didn't pass its signature check; nothing written")
        return out

    def write(self, root, why="Dynasty Save Editor changes"):
        S._check_not_running()
        out = self.built(root)
        b = S.backup_folder(root, self.folder, why)
        dat = os.path.join(self.folder, "data.dat")
        with open(dat + ".part", "wb") as f:
            f.write(out)
        os.replace(dat + ".part", dat)
        if not self.rosters:
            self.note_edits(root)
        return b


def open_save(folder):
    return Editor(folder)


def without06(folder):
    """data.dat with MVP 06's deliveries and stances changed to the nearest of MVP 05's, for a version that hasn't got
    them (the exports); None when nobody has one"""
    import draft05
    e, some = Editor(folder), 0
    near = {"rec": ("stance", draft05._STANCE), "pit": ("delivery", draft05._DELIVERY)}
    rows = [("rec", _record(e.x, row)[0], 60) for row in set(e._rows().values()) if row < 3250]
    rows += [("pit", at, 24) for at in e._prows().values()]
    for where, at, size in rows:
        field, table = near[where]
        bit, width = DETAIL[field][3:5]
        v = int.from_bytes(e.x[at:at + size], "little")
        n = ((v >> bit) & ((1 << width) - 1)) - OWN[field]
        if n >= 0:
            v = v & ~(((1 << width) - 1) << bit) | (table[n] if n < len(table) else 0) << bit
            e.x[at:at + size] = v.to_bytes(size, "little")
            some += 1
    return e.signed() if some else None


def compare(old, new, club=None):
    """What changed from one copy of a save (a backup's folder) to another (the save now): [(player name, [changes])]
    by name, each change a line ("Contact vs RHP 72 to 80", "club Royals to Yankees", "hurt: 12 days"): his club,
    contract, ratings, pitching, positions, player info and injury. club(franchise index) names a club (else "club
    7"). Day-to-day things (stats, the days left on an injury) are left out."""
    a, b = Editor(old), Editor(new)
    if a.rosters or b.rosters:
        raise EditError("comparing is for dynasty saves")
    sa, sb = a.save, b.save
    club = club or (lambda i: f"club {i + 1}")
    where = lambda s: {k: i for i, ks in s["rosters"].items() for k in ks}
    wa, wb = where(sa), where(sb)
    money = lambda c: f"${c[0] / 1e6:.1f}M x {c[1]}" if c else "none"
    xa, xb = bytes(a.x), bytes(b.x)
    rows_a, rows_b = _key_rows(xa), _key_rows(xb)
    out = {}
    for k, name in sb["names"].items():
        if k not in sa["names"]:
            continue
        ch = []
        if sa["names"][k] != name:
            ch.append(f"renamed from {sa['names'][k]}")
        if wa.get(k) != wb.get(k):
            ch.append(f"club {club(wa[k]) if k in wa else 'none (minors or free agent)'} to "
                      f"{club(wb[k]) if k in wb else 'none (minors or free agent)'}")
        ca, cb = sa["contracts"].get(k), sb["contracts"].get(k)
        if ca != cb and not (ca and cb and ca[0] == cb[0] and ca[1] - cb[1] == 1):  # (a year gone by: not a change)
            ch.append(f"contract {money(ca)} to {money(cb)}")
        for (n, va), vb in zip(zip(list(RATING_NAMES.values()),
                                   list(sa["ratings"].get(k, ())) + [sa["speeds"].get(k)] + list(sa["fielding"].get(k, ()))),
                               list(sb["ratings"].get(k, ())) + [sb["speeds"].get(k)] + list(sb["fielding"].get(k, ()))):
            if va is not None and vb is not None and va != vb:
                ch.append(f"{n} {va} to {vb}")
        pa, pb = sa["pitch_ratings"].get(k), sb["pitch_ratings"].get(k)
        if pa and pb:
            if pa["stamina"] != pb["stamina"]:
                ch.append(f"Stamina {pa['stamina']} to {pb['stamina']}")
            for t, i in (("Fastball control", 0), ("Fastball velocity", 1)):
                if pa["fb"][i] != pb["fb"][i]:
                    ch.append(f"{t} {pa['fb'][i]} to {pb['fb'][i]}")
            if pa["pitches"] != pb["pitches"] or pa.get("types") != pb.get("types"):
                ch.append("pitches changed")
        p_a = (sa["pos_codes"].get(k), sa["sec_codes"].get(k))
        p_b = (sb["pos_codes"].get(k), sb["sec_codes"].get(k))
        if p_a != p_b and None not in p_a + p_b:
            pn = lambda p: PRIMARY.get(p[0], "?") + ("" if p[0] in PITCHER or p[1] == p[0] else
                                                     "/" + SECONDARY.get(p[1], "?"))
            ch.append(f"position {pn(p_a)} to {pn(p_b)}")
        if k in rows_a and k in rows_b and rows_a[k] < 3250 and rows_b[k] < 3250:
            ra, rb = _record(xa, rows_a[k])[1], _record(xb, rows_b[k])[1]
            if ra != rb:
                ia, ib = a.info(k), b.info(k)
                for f_, show in (("number", lambda v: f"#{v}"), ("bats", lambda v: "bats " + BATS[v]),
                                 ("throws", lambda v: "throws " + THROWS[v]),
                                 ("height", lambda v: f"{v // 12}'{v % 12}\""), ("weight", lambda v: f"{v} lb"),
                                 ("born", lambda v: f"born {v}")):
                    if ia[f_] != ib[f_]:
                        ch.append(f"{show(ia[f_])} to {show(ib[f_])}")
                if a.personality(k) != b.personality(k):
                    ch.append(f"personality {N.PERSONALITIES[a.personality(k)]} to {N.PERSONALITIES[b.personality(k)]}")
                ta, tb = a.status(k), b.status(k)
                if ta["code"] != tb["code"]:
                    ch.append(f"status {ta['level']} {ta['role']} to {tb['level']} {tb['role']}")
                ja, jb = a.injury(k), b.injury(k)
                if bool(ja) != bool(jb):
                    ch.append(f"hurt: {jb[1]} days" if jb else "healed")
        if ch:
            out[k] = (name, ch)
    return sorted(out.values())


def earlier_copies(root, folder):
    """[(label, folder)]: the backups of this save, oldest first (save backups/<time>/E/UDATA/45410056/<its folder>:
    the game's, made each time it starts, and the Launcher's), to bring a retired player back from"""
    out = []
    for st, f in S.backup_files(root, os.path.basename(folder.rstrip("/\\"))):  # (from before a rename too)
        when = datetime.datetime.fromtimestamp(os.path.getmtime(f))
        out.append((f"{when:%m-%d-%Y %I:%M %p} (backup: {st})", os.path.dirname(f)))
    return out


def movement_shown(v):
    """the record's movement (0-15) as the game shows it: 0-50 by tens, then 55-95 by fives, and 99 at the top (Mike
    Sweeney's fielding and durability set to 15 read 99 on the Edit Player screen)"""
    return 10 * v if v <= 5 else 99 if v == 15 else 50 + 5 * (v - 5)


def movement_kept(shown):
    """the game's 0-100 movement as the record keeps it (the nearest step)"""
    return min(range(16), key=lambda v: abs(movement_shown(v) - shown))
