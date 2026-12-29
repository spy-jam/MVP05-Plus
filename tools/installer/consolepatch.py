"""Console Patcher: MVP05-Plus's schedules, season length and Dynasty Adjustments written into a console copy of MVP
Baseball 2005, for Dolphin or Swiss (GameCube), xemu or an Xbox (Xbox) and PCSX2 (PS2): the same changes on all three.

  open_target(path)          what's there: an Xbox image or folder, a GameCube image, a PS2 image
  available(platform)        the options that platform takes
  patch(path, dest, options) a patched copy at dest (an image), or the folder itself (its changed files kept first as
                             <name>.orig, and put back first when it's patched again); [what was done, ...]

options: schedule (three season files, as schedules.season_files gives them), games (the season's length; taken from
the schedule when one is given), goals (dynasty goals sized for the season), mods (mod_files(root): files in place of
the disc's), tuning ([(record, field, value)] for datafile.txt: the Gameplay Adjustments, tuning05.gameplay_edits) and
tuning_what (their names), and the Dynasty Adjustments in CODE_OPTIONS and DATA_OPTIONS (the same on every console).

What was done is kept with the result (read_record): at the image's end, after everything the disc reads, or in
mvp05plus-patch.json in an Xbox folder. A disc with one is refused: patch the original.

Each change to the game's code checks the bytes it replaces first: a different build, or one already patched another
way, is refused before anything is written. Files on a disc image are rewritten where they are when they fit, or
added at the image's end (the directory entry pointed there) when they don't.
"""
import os
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (HERE, os.path.join(HERE, "..", "saves")):
    if p not in sys.path:
        sys.path.insert(0, p)

import discs as D  # noqa: E402
import schedules as S  # noqa: E402

SCHEDULE = "data/database/schedule.big"
DATAFILE = "data/datafile/datafile.big"
SECTOR = 2048


class PatchError(Exception):
    pass


ALREADY = ("this disc was patched before: patch a copy of your original disc instead (patching it again would size "
           "the dynasty goals twice)")


# ---------------------------------------------------------------- what each platform takes

DATA_OPTIONS = ("dev_speed", "aging", "dev_balance", "retirement", "rookie_quality", "resign_chance")  # data files: every disc
CODE_OPTIONS = ("rookie_pitches", "five_man", "rest_max", "cpu_rest_fix", "trainer", "budget_growth", "energy_recovery", "energy_use",
                "energy_tired", "injury_length", "injury_season", "pt_hitters", "pt_pitchers", "chemistry", "closers")
OPTIONS = {p: ("schedule", "games", "goals", "mods", "tuning", "tuning_what") + CODE_OPTIONS + DATA_OPTIONS
           for p in ("xbox", "gamecube", "ps2")}
NAMES = {"xbox": "Xbox", "gamecube": "GameCube", "ps2": "PS2"}


def available(platform):
    return OPTIONS[platform]


def detect(path):
    """'xbox', 'gamecube' or 'ps2' for an image or folder, or PatchError"""
    if os.path.isdir(path):
        D.XboxFolder(path)  # (raises when there's no default.xbe)
        return "xbox"
    with open(path, "rb") as f:
        head = f.read(0x440)
    if len(head) >= 0x20 and struct.unpack_from(">I", head, 0x1C)[0] == 0xC2339F3D:
        return "gamecube"
    for opener, name in ((D.open_xbox, "xbox"), (D.open_ps2, "ps2")):
        try:
            opener(path).close()
            return name
        except D.DiscError:
            continue
    raise PatchError("that isn't an MVP Baseball 2005 disc image (Xbox, GameCube or PS2) or Xbox game folder. "
                     "Compressed images (.rvz, .gcz, .chd) need converting to .iso first.")


def open_target(path):
    """(platform, disc) after checking it's MVP 2005 for that console"""
    platform = detect(path)
    try:
        disc = {"xbox": D.open_xbox, "gamecube": D.open_gamecube, "ps2": D.open_ps2}[platform](path)
    except D.DiscError as e:
        raise PatchError(str(e))
    return platform, disc


# ---------------------------------------------------------------- Xbox code patches (default.xbe, by address)

XBOX_CAVE = (0x443464, 0x443468, 0x44346C)  # int3 padding at the end of .text: room for three constants


PITCHES_WHAT = "rookies' pitches: rare ones break down, not up; two-seamers to the arm side"
ROOKIE_WHAT = "rookies: their star levels drawn, not the retired players'"


def _f32(x):
    return struct.pack("<f", x)


def _jmp_ops(va, old_target, new_target):
    """the 4-byte operand of an instruction at va addressing old_target, changed to new_target"""
    return va, struct.pack("<I", old_target), struct.pack("<I", new_target)


def xbox_patches(o):
    """[(address, old bytes, new bytes, what)] for options o"""
    out = []
    games = o.get("games")
    if games and games != 162:
        out.append((0x19D1A3, struct.pack("<I", 162), struct.pack("<I", games),
                    f"the season is {games} games (it ends by itself)"))
        if o.get("goals"):
            ff = max(1, round(40 * games / 162))
            out += [(0x5B8C30, _f32(486.0), _f32(3.0 * games), f"win-percentage goal: checked over 3 x {games} games"),
                    (0x49A085, struct.pack("<I", 162), struct.pack("<I", games),
                     f"win-percentage goal's progress: {games} a season"),
                    (0x499999, b"\x28", bytes([ff]), f"40/40 goal: {ff} home runs"),
                    (0x49999E, b"\x28", bytes([ff]), f"40/40 goal: {ff} steals")]
    if o.get("five_man"):
        # pitchers' daily rest (0x44A4E0): 10 + 15% of stamina + up to (rating - 70) / 30 x 5 at random, halved
        out += [(0x44A539, b"\x0a", b"\x05", "pitchers' rest: 5 a day instead of 10"),
                _jmp_ops(0x44A505, 0x5901B4, 0x58EADC) + ("pitchers' rest: half the random bonus",),
                (XBOX_CAVE[0], b"\xcc" * 4, _f32(-0.075), "pitchers' rest: 7.5% of the rating instead of 15%"),
                _jmp_ops(0x44A52A, 0x592AD8, XBOX_CAVE[0]) + ("pitchers' rest: 7.5% of the rating instead of 15%",)]
    n = o.get("rest_max")
    if n and n != 2:
        if not 1 <= n <= 9:
            raise PatchError("a CPU club rests 1 to 9 a game")
        out.append((0x1D050F, b"\x02", bytes([n]), f"CPU clubs rest up to {n} tired regulars a game"))
    if o.get("rookie_quality") in ROOKIE_SHARES:
        # the winter's call of 0x4842F0: its second argument 1, the star level drawn from star.csv, not the retired player's
        out.append((0x49CA02, b"\x6a\x00\x6a\x01", b"\x6a\x01\x6a\x01", ROOKIE_WHAT))
    if o.get("rookie_pitches"):
        # 0x449700, the way a rookie's pitch breaks by type: past 9, 4 (push 4; pop eax; pop esi; ret), not 0; a two-seamer's
        # sete made setne, so the hands' 5 and 3 change places
        out += [(0x449786, bytes.fromhex("33d28bc25ec3"), bytes.fromhex("6a04585ec3cc"), PITCHES_WHAT),
                (0x44976B, b"\x0f\x94\xc2", b"\x0f\x95\xc2", PITCHES_WHAT)]
    if o.get("cpu_rest_fix"):
        # 0x1A72D0's column (level - 1) / 2 (always 0) made the level itself: dec eax and sar eax,1 taken out
        out += [(0x1A72D6, b"\x48", b"\x90", "CPU resting: less late in the season (1 of 2)"),
                (0x1A72DC, b"\xd1\xf8", b"\x90\x90", "CPU resting: least in the playoffs (2 of 2)")]
    t = o.get("trainer")
    if t:
        if not 40 <= t <= 100:
            raise PatchError("a trainer's rating is 40 to 100")
        # 0x1C6C20: every club's trainer rated t (both of its paths through the <70 branch, its constant 1/34
        # made 1/30 when t is 70 or more): push t - 70 / pop eax in place of add eax,-70
        f = 1 / 30 if t >= 70 else 1 / 34
        out += [(0x1C6E8F, b"\x7c", b"\xeb", f"trainers: every club's trainer rated {t}"),
                (0x1C6EA2, b"\x83\xc0\xba", bytes([0x6A, (t - 70) & 0xFF, 0x58]),
                 f"trainers: every club's trainer rated {t}"),
                (0x5AEB34, _f32(1 / 34), _f32(f), f"trainers: every club's trainer rated {t}")]
    g = o.get("budget_growth")
    if g is not None and g != 60:
        if not 0 <= g <= 60:
            raise PatchError("CPU budget growth is 0 to 60 ($100K steps)")
        out.append((0x636004, struct.pack("<I", 60), struct.pack("<I", g),
                    f"CPU clubs' budgets grow ${g / 10:g}M a spring"))
    e = o.get("energy_recovery")
    if e and e != 30:
        if not 5 <= e <= 60:
            raise PatchError("energy recovery is 5 to 60")
        out += [(XBOX_CAVE[1], b"\xcc" * 4, _f32(float(e)), f"players get back {e} energy on a day off"),
                _jmp_ops(0x4609B8, 0x58E2A0, XBOX_CAVE[1]) + (f"players get back {e} energy on a day off",)]
    u = o.get("energy_use")
    if u and u != 100:
        if not 10 <= u <= 500:
            raise PatchError("energy use is 10% to 500%")
        # the day's loss round(2 x (wear - 1)) (0x4609D0): its 2.0 made 2 x energy_use%
        out += [(XBOX_CAVE[2], b"\xcc" * 4, _f32(2.0 * u / 100), f"players lose {u}% of the game's energy a day"),
                _jmp_ops(0x4609D4, 0x58E254, XBOX_CAVE[2]) + (f"players lose {u}% of the game's energy a day",)]
    t = o.get("energy_tired")
    if t and t != 60:
        if not 20 <= t <= 90:
            raise PatchError("tired below is 20 to 90")
        # each "under 60" (cmp r,0x3C) made t, and the two penalty tables (by energy / 10) rebuilt for t in the
        # never-called 0x8ED50 (9 entries each): a band's middle energy (of those under t) taken as energy x 60 / t
        # on the game's tables
        bat, fld = (10, 7, 5, 3, 2, 1), (3, 2, 2, 1, 1, 0)

        def table(base):
            vals = []
            for i in range(9):  # (the band's middle, of its energies under t)
                mid = (10 * i + min(10 * i + 9, t - 1)) / 2
                j = int(mid * 60 / t) // 10
                vals.append(base[j] if 10 * i < t and j < 6 else 0)
            return struct.pack("<9i", *vals)
        out.append((XBOX_DEAD, XBOX_DEAD_BYTES[:72], table(bat) + table(fld),
                    f"tired below {t}"))
        for at in (0x1AE39B, 0x1CC513, 0x1CC5CD, 0x1AE40B, 0x1CC624):
            out.append((at + 2, b"\x3c", bytes([t]), f"tired below {t}"))
        for at in (0x1AE3B7, 0x1CC52C, 0x1CC5E6):
            out.append(_jmp_ops(at, 0x5AB418, XBOX_DEAD) + (f"tired below {t}",))
        for at in (0x1AE427, 0x1CC63D):
            out.append(_jmp_ops(at, 0x5AB430, XBOX_DEAD + 36) + (f"tired below {t}",))
    pct = o.get("injury_length") or 100
    games = o.get("games") or 162
    f = pct / 100 * (games / 162 if o.get("injury_season") and 12 <= games < 162 else 1)
    if abs(f - 1) > 1e-9:
        if not 0.1 <= pct / 100 <= 4:
            raise PatchError("injury length is 10% to 400%")
        # each kind's two day ranges (0x62D480: four tables of 50); 0 (a suspension's, no injury) kept
        vals = INJURY_DAYS
        new = _injury_days(f)
        out.append((0x62D480, struct.pack("<200I", *vals), struct.pack("<200I", *new),
                    f"injuries {round(f * 100)}% as long" + (f" ({pct}%, sized to {games} games)"
                                                              if o.get("injury_season") and games < 162 else "")))
    c = o.get("chemistry")
    if c is not None and c != 100:
        if not 0 <= c <= 300:
            raise PatchError("team chemistry's effect is 0% to 300%")
        # 0x1B4870: each rating moved by chemistry x 0.1 x 0.7; its 0.1 (0x58E274, shared) made 0.1 x c% in free room
        out += [(XBOX_DEAD + 72, XBOX_DEAD_BYTES[72:76], _f32(0.1 * c / 100), f"team chemistry's effect {c}%"),
                _jmp_ops(0x1B48C7, 0x58E274, XBOX_DEAD + 72) + (f"team chemistry's effect {c}%",)]
    k = o.get("closers")
    if k and k != 20:
        if not 5 <= k <= 100:
            raise PatchError("a closer's mark is 0.05 to 1.00 save chances a game")
        # 0x45FAD0: a Closer at 0.2 save chances a game (0x58E688, shared): its comparison pointed at k / 100
        out += [(XBOX_DEAD + 76, XBOX_DEAD_BYTES[76:80], _f32(k / 100), f"a Closer at {k / 100:.2f} save chances a game"),
                _jmp_ops(0x45FB52, 0x58E688, XBOX_DEAD + 76) + (f"a Closer at {k / 100:.2f} save chances a game",)]
    h = o.get("pt_hitters")
    if h:
        out.append((0x5AF164, struct.pack("<4f", 4.2, 3.5, 2.65, 1.35), struct.pack("<4f", *h),
                    "hitters' playing time: " + " / ".join(f"{x:g}" for x in h) + " plate appearances a game"))
    pp = o.get("pt_pitchers")
    if pp:
        out.append((0x5AF174, bytes(PT_PITCH), bytes(pp), "pitchers' playing time (starts and games they expect)"))
    return out


XBOX_DEAD = 0x8ED50  # a function nothing calls or points to (FORMAT_NOTES: the third pitcher injury roll): free room
XBOX_DEAD_BYTES = bytes.fromhex("558bec6aff684897410064a100000000506489250000000083ec74f30f1005cc0859000f2f450c538bd9"
                                "0f87c8010000e8fb78ffff84c00f84bb0100008b450883f80ec745f01b00000077390fb68070")
INJURY_DAYS = (1, 1, 1, 2, 10, 10, 5, 5, 10, 3, 3, 7, 10, 1, 3, 1, 1, 7, 7, 7, 1, 3, 1, 1, 3, 40, 40, 10, 10, 14, 14,
               14, 21, 21, 21, 21, 14, 30, 21, 1, 15, 60, 30, 30, 40, 50, 50, 50, 40, 0, 1, 15, 15, 15, 20, 20, 10,
               10, 15, 14, 14, 10, 15, 3, 14, 14, 3, 15, 15, 15, 15, 15, 15, 4, 7, 60, 60, 21, 21, 20, 20, 20, 28, 40,
               40, 28, 20, 60, 40, 28, 30, 100, 50, 50, 60, 100, 100, 80, 60, 0, 1, 15, 15, 15, 20, 20, 10, 10, 15,
               14, 14, 10, 15, 3, 14, 14, 3, 15, 15, 15, 15, 15, 15, 2, 7, 365, 365, 22, 22, 21, 21, 21, 29, 29, 29,
               29, 21, 61, 60, 29, 31, 61, 51, 51, 51, 61, 61, 61, 61, 0, 1, 15, 15, 15, 20, 20, 10, 10, 15, 14, 14,
               10, 15, 3, 14, 14, 3, 15, 15, 15, 15, 15, 15, 5, 7, 365, 365, 35, 35, 28, 28, 28, 40, 40, 40, 40, 28,
               120, 365, 65, 60, 365, 70, 70, 70, 365, 365, 365, 365, 0)
PT_PITCH = (1, 4, 8, 12, 16, 20, 24, 28, 32, 1, 3, 7, 10, 13, 17, 20, 23, 27, 1, 1, 3, 5, 7, 9, 11, 13, 15, 1, 7, 16, 25,
            34, 43, 52, 60, 68)


# ---------------------------------------------------------------- GameCube (Start.dol) and PS2 (SLUS_211.35) patches
# Found from the Xbox game's: the same data tables (byte for byte, in each console's byte order) and the same code
# around them (FORMAT_NOTES "Console Patcher"). GameCube: words (big-endian) by address, through gciso; PS2: bytes
# (little-endian) by address in its one load segment (file offset = address - 0x100000 + 0x1000).

def _bf(x):
    return struct.unpack(">I", struct.pack(">f", x))[0]


def _lf_hi(x):
    """the top 16 bits of a float, rounded (a MIPS lui of it)"""
    w = struct.unpack("<I", struct.pack("<f", x))[0]
    return ((w + 0x8000) >> 16) & 0xFFFF


GC_GOALS = (0x805BD03C, 0x8054DB74, 0x8054D274, 0x8054D27C)
GC_FREE = 0x80415B30  # an SDK function nothing calls, points to or builds the address of: room for a constant
GC_TIRED = ((0x8008040C, 0x80080414, 0x8008041C, 0x8008042C), (0x80080480, 0x80080488, 0x80080490, 0x800804A0))


def _magic(t):
    """(M, s) with (e x M) >> (32 + s) == e x 6 // t for every energy e under t (mulhw then srawi s)"""
    for sh in (2, 1, 0):
        m = -(-(1 << (32 + sh)) * 6 // t)
        if m < 1 << 31 and all((e * m) >> (32 + sh) == e * 6 // t for e in range(t)):
            return m, sh
    raise PatchError(f"tired below {t} can't be set on the GameCube")


def _words(addr, old_bytes, new_bytes, what):
    """byte strings (big-endian, whole words) as gciso word patches"""
    n = len(old_bytes) // 4
    o, w = struct.unpack(">%dI" % n, old_bytes), struct.unpack(">%dI" % n, new_bytes)
    return [(addr + 4 * i, a, b, what) for i, (a, b) in enumerate(zip(o, w)) if a != b]


def gc_patches(o):
    """[(address, old word, new word, what)] beyond gciso.patches (season, goals, pitchers' rest)"""
    out = []
    n = o.get("rest_max")
    if n and n != 2:
        if not 1 <= n <= 9:
            raise PatchError("a CPU club rests 1 to 9 a game")
        out.append((0x8009CC94, 0x28000001, 0x28000000 | (n - 1), f"CPU clubs rest up to {n} tired regulars a game"))
    if o.get("rookie_quality") in ROOKIE_SHARES:
        out.append((0x80553F50, 0x38A00000, 0x38A00001, ROOKIE_WHAT))  # (li r5,1 before the winter's bl 0x80547610)
    if o.get("rookie_pitches"):  # 0x805495DC: types past 9 to its "4" (type 0, the fastball, stays 0); bne made beq
        out += [(0x80549640, 0x48000098, 0x48000068, PITCHES_WHAT),
                (0x805496B8, 0x40820024, 0x41820024, PITCHES_WHAT)]
    if o.get("cpu_rest_fix"):
        out += [(0x8009CCC0, 0x38A5FFFF, 0x60000000, "CPU resting: less late in the season (1 of 2)"),
                (0x8009CCD4, 0x7CA50E70, 0x60000000, "CPU resting: least in the playoffs (2 of 2)")]
    t = o.get("trainer")
    if t:
        if not 40 <= t <= 100:
            raise PatchError("a trainer's rating is 40 to 100")
        out += [(0x800A5384, 0x2C030045, 0x38600000 | t, f"trainers: every club's trainer rated {t}"),
                (0x800A5388, 0x4081002C, 0x60000000 if t >= 70 else 0x4800002C,
                 f"trainers: every club's trainer rated {t}")]
    g = o.get("budget_growth")
    if g is not None and g != 60:
        if not 0 <= g <= 60:
            raise PatchError("CPU budget growth is 0 to 60 ($100K steps)")
        out.append((0x80622B80, 60, g, f"CPU clubs' budgets grow ${g / 10:g}M a spring"))
    e = o.get("energy_recovery")
    if e and e != 30:
        if not 5 <= e <= 60:
            raise PatchError("energy recovery is 5 to 60")
        out.append((0x805FF6A0, _bf(30.0), _bf(float(e)), f"players get back {e} energy on a day off"))
    u = o.get("energy_use")
    if u and u != 100:
        if not 10 <= u <= 500:
            raise PatchError("energy use is 10% to 500%")
        hi, lo = (GC_FREE + 0x8000) >> 16, GC_FREE & 0xFFFF
        what = f"players lose {u}% of the game's energy a day"
        out += [(GC_FREE, 0x9421FD40, _bf(2.0 * u / 100), f"players lose {u}% of the game's energy a day"),
                (0x8055A5F8, 0x3D208060, 0x3D200000 | hi, what), (0x8055A5FC, 0xEC00002A, 0xC1890000 | lo, what),
                (0x8055A600, 0xC189F6A4, 0xEC000332, what), (0x8055A604, 0xD001000C, 0x3D208060, what),
                (0x8055A608, 0xC001000C, 0xC189F6A4, what)]
    t = o.get("energy_tired")
    if t and t != 60:
        if not 20 <= t <= 90:
            raise PatchError("tired below is 20 to 90")
        m, sh = _magic(t)
        for cmp_at, lis_at, ori_at, sra_at in GC_TIRED:
            out += [(cmp_at, 0x2C03003B, 0x2C030000 | (t - 1), f"tired below {t}"),
                    (lis_at, 0x3C006666, 0x3C000000 | (m >> 16), f"tired below {t}"),
                    (ori_at, 0x60006667, 0x60000000 | (m & 0xFFFF), f"tired below {t}"),
                    (sra_at, 0x7C001670, 0x7C000670 | (sh << 11), f"tired below {t}")]
    out += _common_data(o, ">", lambda addr, old, new, what: _words(addr, old, new, what),
                        injury=0x8061D820, hit=0x80602590, pitch=0x806025A0)
    c = o.get("chemistry")
    if c is not None and c != 100:
        if not 0 <= c <= 300:
            raise PatchError("team chemistry's effect is 0% to 300%")
        out.append((0x805B5950, _bf(0.1), _bf(0.1 * c / 100), f"team chemistry's effect {c}%"))
    k = o.get("closers")
    if k and k != 20:
        if not 5 <= k <= 100:
            raise PatchError("a closer's mark is 0.05 to 1.00 save chances a game")
        out.append((0x805FF3C0, _bf(0.2), _bf(k / 100), f"a Closer at {k / 100:.2f} save chances a game"))
    return out


def _injury_days(f):
    """the injury table made f times as long, as on PC: the game keeps at most 255 days (its 365s are 255), so
    the 365s are scaled from 255 too, and nothing goes past 255; 0 kept"""
    return [v if v == 0 else max(1, min(255, int(min(v, 255) * f + 0.5))) for v in INJURY_DAYS]


def _common_data(o, e, emit, injury, hit, pitch):
    """the data tables every console has: injury days, playing time"""
    out = []
    pct = o.get("injury_length") or 100
    games = o.get("games") or 162
    f = pct / 100 * (games / 162 if o.get("injury_season") and 12 <= games < 162 else 1)
    if abs(f - 1) > 1e-9:
        if not 0.1 <= pct / 100 <= 4:
            raise PatchError("injury length is 10% to 400%")
        new = _injury_days(f)
        out += emit(injury, struct.pack(e + "200I", *INJURY_DAYS), struct.pack(e + "200I", *new),
                    f"injuries {round(f * 100)}% as long" + (f" ({pct}%, sized to {games} games)"
                                                              if o.get("injury_season") and games < 162 else ""))
    h = o.get("pt_hitters")
    if h:
        out += emit(hit, struct.pack(e + "4f", 4.2, 3.5, 2.65, 1.35), struct.pack(e + "4f", *h),
                    "hitters' playing time: " + " / ".join(f"{x:g}" for x in h) + " plate appearances a game")
    pp = o.get("pt_pitchers")
    if pp:
        out += emit(pitch, bytes(PT_PITCH), bytes(pp), "pitchers' playing time (starts and games they expect)")
    return out


PS2_SEASON = 0x196A70  # li v0,162 ; the majors' season length (0x196A48: by level)


def _mw(v):
    return struct.pack("<I", v)


def ps2_patches(o):
    """[(address, old bytes, new bytes, what)] for SLUS_211.35"""
    out = []

    def word(addr, old, new, what):
        out.append((addr, _mw(old), _mw(new), what))
    games = o.get("games")
    if games and games != 162:
        ff = max(1, round(40 * games / 162))
        word(PS2_SEASON, 0x240200A2, 0x24020000 | games, f"the season is {games} games (it ends by itself)")
        if o.get("goals"):
            word(0x1EF378, 0x3C0143F3, 0x3C010000 | _lf_hi(3.0 * games),
                 f"win-percentage goal: checked over 3 x {games} games")
            word(0x6F43D0, 0x240900A2, 0x24090000 | games, f"win-percentage goal's progress: {games} a season")
            word(0x6F398C, 0x2A100028, 0x2A100000 | ff, f"40/40 goal: {ff} home runs")
            word(0x6F3998, 0x28420028, 0x28420000 | ff, f"40/40 goal: {ff} steals")
    if o.get("five_man"):
        word(0x74E750, 0x2483000A, 0x24830005, "pitchers' rest: 5 a day instead of 10")
        word(0x74E744, 0x3C013E19, 0x3C013D99, "pitchers' rest: 7.5% of the rating instead of 15%")
        word(0x74E6E0, 0x3C0140A0, 0x3C014020, "pitchers' rest: half the random bonus")
    n = o.get("rest_max")
    if n and n != 2:
        if not 1 <= n <= 9:
            raise PatchError("a CPU club rests 1 to 9 a game")
        word(0x1AF148, 0x2C420002, 0x2C420000 | n, f"CPU clubs rest up to {n} tired regulars a game")
    if o.get("rookie_quality") in ROOKIE_SHARES:
        word(0x6FA980, 0x0000302D, 0x24060001, ROOKIE_WHAT)  # (li a2,1 in the delay slot of the winter's jal 0x6edc28)
    if o.get("rookie_pitches"):  # (written out in the rookie maker once a pitch: s2 starts as 4, not 0; 3 and 5 change places)
        for none, arm in ((0x6F2660, 0x6F2710), (0x6F2810, 0x6F28C0), (0x6F29A4, 0x6F2A54), (0x6F2B38, 0x6F2BE8)):
            word(none, 0x0000902D, 0x24120004, PITCHES_WHAT)
            word(arm, 0x24120003, 0x24120005, PITCHES_WHAT)
            word(arm + 4, 0x24020005, 0x24020003, PITCHES_WHAT)
    if o.get("cpu_rest_fix"):
        word(0x1AF178, 0x24C6FFFF, 0, "CPU resting: less late in the season (1 of 2)")
        word(0x1AF190, 0x00063043, 0, "CPU resting: least in the playoffs (2 of 2)")
    t = o.get("trainer")
    if t:
        if not 40 <= t <= 100:
            raise PatchError("a trainer's rating is 40 to 100")
        word(0x1B7CCC, 0x28620046, 0x24020000 | (1 if t < 70 else 0), f"trainers: every club's trainer rated {t}")
        word(0x1B7CD4, 0x2462FFBA, 0x24020000 | ((t - 70) & 0xFFFF), f"trainers: every club's trainer rated {t}")
    g = o.get("budget_growth")
    if g is not None and g != 60:
        if not 0 <= g <= 60:
            raise PatchError("CPU budget growth is 0 to 60 ($100K steps)")
        word(0x7E0C00, 60, g, f"CPU clubs' budgets grow ${g / 10:g}M a spring")
    e = o.get("energy_recovery")
    if e and e != 30:
        if not 5 <= e <= 60:
            raise PatchError("energy recovery is 5 to 60")
        word(0x700334, 0x3C0141F0, 0x3C010000 | _lf_hi(float(e)), f"players get back {e} energy on a day off")
    u = o.get("energy_use")
    if u and u != 100:
        if not 10 <= u <= 500:
            raise PatchError("energy use is 10% to 500%")
        # the loss's x 2 (add.s f1,f1,f1) made x 2 x u% (mul.s by a constant in f2), its 0.5 reloaded after
        what = f"players lose {u}% of the game's energy a day"
        old = (0x3C013F00, 0x44811000, 0x46010840, 0xE7A10004, 0xC7A00004, 0x46020000)
        new = (0x3C010000 | _lf_hi(2.0 * u / 100), 0x44811000, 0x46020842, 0x3C013F00, 0x44811000, 0x46020800)
        for i, (a, b) in enumerate(zip(old, new)):
            if a != b:
                word(0x700360 + 4 * i, a, b, what)
    t = o.get("energy_tired")
    if t and t != 60:
        if not 20 <= t <= 90:
            raise PatchError("tired below is 20 to 90")
        d = -(-t // 6)  # (energy / d: six steps under t, as the game's energy / 10 under 60)
        for at in (0x1926AC, 0x192724):
            word(at, 0x2862003C, 0x28620000 | t, f"tired below {t}")
            word(at + 8, 0x2402000A, 0x24020000 | d, f"tired below {t}")
    out += _common_data(o, "<", lambda addr, old, new, what: [(addr, old, new, what)],
                        injury=0x7DB540, hit=0x8AA028, pitch=0x8AA038)
    c = o.get("chemistry")
    if c is not None and c != 100:
        if not 0 <= c <= 300:
            raise PatchError("team chemistry's effect is 0% to 300%")
        w = struct.unpack("<I", struct.pack("<f", 0.1 * c / 100))[0]
        word(0x1AE284, 0x3C013DCC, 0x3C010000 | (w >> 16), f"team chemistry's effect {c}%")
        word(0x1AE288, 0x3421CCCD, 0x34210000 | (w & 0xFFFF), f"team chemistry's effect {c}%")
    k = o.get("closers")
    if k and k != 20:
        if not 5 <= k <= 100:
            raise PatchError("a closer's mark is 0.05 to 1.00 save chances a game")
        w = struct.unpack("<I", struct.pack("<f", k / 100))[0]
        for at in (0x6F857C, 0x74D500):  # (two copies of the role code)
            word(at, 0x3C013E4C, 0x3C010000 | (w >> 16), f"a Closer at {k / 100:.2f} save chances a game")
            word(at + 4, 0x3421CCCD, 0x34210000 | (w & 0xFFFF), f"a Closer at {k / 100:.2f} save chances a game")
    return out


def ps2_offset(head, va):
    """SLUS_211.35's one load segment"""
    if head[:4] != b"\x7fELF":
        raise PatchError("this disc's SLUS_211.35 isn't the game's program")
    phoff = struct.unpack_from("<I", head, 0x1C)[0]
    _, off, vaddr, _, filesz = struct.unpack_from("<IIIII", head, phoff)
    if not vaddr <= va < vaddr + filesz:
        raise PatchError(f"{va:#x} isn't in the game's program")
    return off + va - vaddr


def xbe_offset(xbe_head, va):
    base = struct.unpack_from("<I", xbe_head, 0x104)[0]
    n = struct.unpack_from("<I", xbe_head, 0x11C)[0]
    sh = struct.unpack_from("<I", xbe_head, 0x120)[0] - base
    for i in range(n):
        _, sva, vsize, raw, rsize = struct.unpack_from("<IIIII", xbe_head, sh + 56 * i)
        if sva <= va < sva + min(vsize, rsize):
            return raw + va - sva
    raise PatchError(f"{va:#x} isn't in the game's program")


def _patch_bytes(f, base, head, todo_list, where):
    """the byte patches into the file f (the program at base); all checked before any is written"""
    done, todo = [], []
    for va, old, new, what in todo_list:
        at = base + where(head, va)
        f.seek(at)
        now = f.read(len(old))
        if now == new:
            done.append(what + " (already)")
        elif now == old:
            todo.append((at, new, what))
        else:
            raise PatchError(f"this game's program isn't the one these patches are for ({va:#x}: {now.hex()}, "
                             f"expected {old.hex()}); nothing was changed. Patch a copy of the original disc.")
    for at, new, what in todo:
        f.seek(at)
        f.write(new)
        done.append(what)
    return done


# ---------------------------------------------------------------- files on an image: where their entries are

def _gc_entries(f):
    """{path: (entry offset in the image, data offset, size)} from a GameCube image's FST"""
    f.seek(0)
    h = f.read(0x440)
    fst, fst_size = struct.unpack_from(">II", h, 0x424)
    f.seek(fst)
    t = f.read(fst_size)
    count = struct.unpack_from(">I", t, 8)[0]
    names = 12 * count
    out, stack = {}, [(count, "")]
    for i in range(1, count):
        while i >= stack[-1][0]:
            stack.pop()
        w, a, b = struct.unpack_from(">III", t, 12 * i)
        o = names + (w & 0xFFFFFF)
        nm = t[o:t.index(b"\0", o)].decode("latin-1").lower()
        if w >> 24:
            stack.append((b, stack[-1][1] + nm + "/"))
        else:
            out[stack[-1][1] + nm] = (fst + 12 * i, a, b)
    return out


def _xbox_entries(f, size):
    """(partition base, {path: (entry offset, data offset, size)}) from an Xbox image's XDVDFS"""
    for base in D.XBOX_PARTITIONS:
        vd = base + 32 * SECTOR
        if vd + SECTOR > size:
            continue
        f.seek(vd)
        h = f.read(SECTOR)
        if h[:20] == D.XDVDFS_MAGIC and h[0x7EC:0x800] == D.XDVDFS_MAGIC:
            break
    else:
        raise PatchError("no Xbox file system found")
    out, seen = {}, set()

    def walk(sector, length, prefix):
        if not length or sector in seen:
            return
        seen.add(sector)
        at = base + sector * SECTOR
        f.seek(at)
        table = f.read(length)
        todo = [0]
        while todo:
            o = todo.pop()
            if o + 14 > len(table):
                continue
            left, right, start, ln, attr, nlen = struct.unpack_from("<HHIIBB", table, o)
            if left == 0xFFFF and right == 0xFFFF:
                continue
            name = table[o + 14:o + 14 + nlen].decode("latin-1").lower()
            if left:
                todo.append(left * 4)
            if right:
                todo.append(right * 4)
            if attr & 0x10:
                walk(start, ln, prefix + name + "/")
            else:
                out[prefix + name] = (at + o, base + start * SECTOR, ln)
    root, rsize = struct.unpack_from("<II", h, 20)
    walk(root, rsize, "")
    return base, out


def _iso_entries(f):
    """{path: (record offset, data offset, size)} from a PS2 image's ISO 9660"""
    f.seek(16 * SECTOR)
    pvd = f.read(SECTOR)
    out, seen = {}, set()

    def walk(rec, prefix):
        ext, size = struct.unpack_from("<I", rec, 2)[0], struct.unpack_from("<I", rec, 10)[0]
        if ext in seen:
            return
        seen.add(ext)
        f.seek(ext * SECTOR)
        data = f.read(size)
        o = 0
        while o < len(data):
            n = data[o]
            if n == 0:
                o = (o // SECTOR + 1) * SECTOR
                continue
            r = data[o:o + n]
            raw = r[33:33 + r[32]]
            if raw not in (b"\0", b"\1"):
                name = raw.decode("latin-1").split(";")[0].rstrip(".").lower()
                if r[25] & 2:
                    walk(r, prefix + name + "/")
                else:
                    out[prefix + name] = (ext * SECTOR + o, struct.unpack_from("<I", r, 2)[0] * SECTOR,
                                          struct.unpack_from("<I", r, 10)[0])
            o += n
    walk(pvd[156:156 + 34], "")
    return out


def _replace_file(f, platform, path, data, entries, xbox_base=0):
    """data in place of the file at path on the image f: where it is when it fits its room, else at the image's end"""
    if path not in entries:
        raise PatchError(f"the disc has no {path}")
    rec, at, size = entries[path]
    f.seek(0, 2)
    end = f.tell()
    if platform == "gamecube":  # (up to whatever comes next: a file, the FST or Start.dol)
        f.seek(0x420)
        dol_at, fst_at = struct.unpack(">II", f.read(8))
        nexts = [a for _, a, _ in entries.values() if a > at] + [x for x in (dol_at, fst_at) if x > at]
        room = (min(nexts) if nexts else end) - at
    else:
        room = (size + SECTOR - 1) // SECTOR * SECTOR
    moved = len(data) > room
    if moved:
        align = 0x8000 if platform == "gamecube" else SECTOR
        at = (end + align - 1) // align * align
    f.seek(at)
    f.write(data)
    if moved and platform != "gamecube":  # (whole sectors, so the image stays a whole number of them)
        f.write(b"\0" * (-len(data) % SECTOR))
    if platform == "gamecube":
        f.seek(rec + 4)
        f.write(struct.pack(">II", at, len(data)))
    elif platform == "xbox":
        f.seek(rec + 4)
        f.write(struct.pack("<II", (at - xbox_base) // SECTOR, len(data)))
    else:
        ext = at // SECTOR
        f.seek(rec + 2)
        f.write(struct.pack("<I", ext) + struct.pack(">I", ext) + struct.pack("<I", len(data)) +
                struct.pack(">I", len(data)))
        if moved:  # the volume's size (the primary volume descriptor)
            f.seek(0, 2)
            sectors = f.tell() // SECTOR
            f.seek(16 * SECTOR + 80)
            f.write(struct.pack("<I", sectors) + struct.pack(">I", sectors))
    entries[path] = (rec, at, len(data))
    return moved


# ---------------------------------------------------------------- the files' new contents

def new_schedule(big, texts):
    """the disc's schedule.big with its three MLB season files replaced (the minors and spring training kept)"""
    S.check_season(texts)
    base = S.read_big(big)
    swap = dict(zip(S.SEASON_FILES, texts))
    if not all(n in dict(base) for n in S.SEASON_FILES):
        raise PatchError("the disc's schedule.big doesn't have the three season files")
    out = S.write_big([(n, S.refpack(swap[n]) if n in swap else d) for n, d in base])
    check = dict(S.read_big(out))
    if [S.unpacked(check[n]) for n in S.SEASON_FILES] != list(texts):
        raise PatchError("the new schedule.big didn't read back right; nothing was changed")
    return out


def new_datafile(big, games):
    import gciso
    try:
        data, n = gciso.goals_datafile(big, games)
    except gciso.IsoError as e:
        raise PatchError(str(e))
    return data, n


# ---------------------------------------------------------------- the whole job

def code_changes(platform, o):
    """the program's changes for options o on this console"""
    if platform == "xbox":
        return xbox_patches(o)
    if platform == "ps2":
        return ps2_patches(o)
    import gciso
    todo = gciso.patches(o.get("games") if o.get("games") != 162 else None, bool(o.get("five_man")))
    if not o.get("goals"):
        todo = [p for p in todo if p[0] == gciso.SEASON_AT or p[0] not in GC_GOALS]
    return todo + gc_patches(o)


def plan(platform, options):
    """the options cleaned for the platform: (options, notes)"""
    o = {k: v for k, v in options.items() if k in OPTIONS[platform] and v not in (None, False)}
    notes = []
    if o.get("schedule"):
        games = S.check_season(list(o["schedule"]))
        o["games"] = games
    games = o.get("games")
    if games is not None and not 12 <= games <= 162:
        raise PatchError("a season is 12 to 162 games")
    if o.get("goals") and not (games and games != 162):
        o.pop("goals")
    if o.get("trainer"):
        notes.append("Trainers apply to owner mode too on a console.")
    return o, notes


RECORD_MAGIC = b"MVP05PLUS-PATCH1"
RECORD_FILE = "mvp05plus-patch.json"


def mod_files(root, chosen=None):
    """{game path, lower case: (file, mod)} from the Mods tab's mods that are on (or the ones in chosen, on or not), the
    first in the list winning"""
    import mods as M
    out = {}
    for name, on in M.read_list(root):
        if not (on if chosen is None else name in chosen):
            continue
        for rel in M.mod_files(root, name):
            key = rel.lower()
            if key not in out and key not in M.NOT_MODDABLE:
                out[key] = (os.path.join(M.mods_dir(root), name, *rel.split("/")), name)
    return out


def edit_tuning(text, edits):
    """datafile.txt (str) with edits [(record, field, value)] made; (text, how many made)"""
    names, out, done = {}, [], 0
    want = {}
    for r, fld, v in edits:
        want.setdefault(r, {})[fld] = str(v)
    for line in text.split("\n"):
        lt, sc = line.find("<"), line.find(";")
        if sc >= 0 and (lt < 0 or lt > sc):  # a field-names line
            names = {}
            for item in line[sc + 1:].split(";"):
                i, _, nm = item.partition(" ")
                if nm:
                    names[nm] = i
        elif lt >= 0:
            gt = line.find(">", lt)
            rec = line[lt + 1:gt] if gt > 0 else ""
            for fld, v in want.get(rec, {}).items():
                i = names.get(fld)
                if i is None:
                    continue
                key = ";" + i + " "
                f = line.find(key, gt)
                if f < 0:
                    continue
                vs = f + len(key)
                ve = line.find(";", vs)
                if ve < 0:
                    continue
                line = line[:vs] + v + line[ve:]
                done += 1
        out.append(line)
    return "\n".join(out), done


def _datafile(big, o):
    """(datafile.big, [what]) with the goals sized and the tuning edits made, or (None, [])"""
    what = []
    if o.get("goals"):
        big, n = new_datafile(big, o["games"])
        what.append(f"dynasty goals sized for {o['games']} games ({n} targets)")
    edits = o.get("tuning") or []
    if edits:
        items = S.read_big(big)
        names = [n for n, _ in items]
        if "datafile.txt" not in [n.lower() for n in names]:
            raise PatchError("the disc's datafile.big has no datafile.txt")
        out, made = [], 0
        for n, d in items:
            if n.lower() == "datafile.txt":
                text, made = edit_tuning(S.unpacked(d).decode("latin-1"), edits)
                d = S.refpack(text.encode("latin-1"))
            out.append((n, d))
        big = S.write_big(out)
        what.append(("; ".join(o.get("tuning_what") or []) or "Gameplay Adjustments") + (
            "" if made == len(edits) else f" ({made} of {len(edits)} numbers found)"))
    return (big if what else None), what


# ---------------------------------------------------------------- dynasty data files (src/common/dynasty_data.cpp)

PROGRESS, ROOKIE, RESIGN = "data/database/progress.big", "data/database/rookie.big", "data/database/resign.csv"


def _num(v):
    return format(v, ".6g")


def _each_row(text, edit):
    out = []
    for line in text.split("\n"):
        cr = line.endswith("\r")
        body = line[:-1] if cr else line
        f = body.split(",")
        if f and f[0][:1].isdigit():
            edit(f)
            body = ",".join(f)
        out.append(body + ("\r" if cr else ""))
    return "\n".join(out)


def _development(t, up_x, down_x):  # progbadj/progpadj: Age,Star,Up,Down,Same
    def e(f):
        if len(f) < 5:
            return
        up, down = float(f[2] or 0) * up_x, float(f[3] or 0) * down_x
        if up + down > 1:
            k = 1 / (up + down)
            up, down = up * k, down * k
        f[2], f[3], f[4] = _num(up), _num(down), _num(max(0.0, 1 - up - down))
    return _each_row(t, e)


def _resign(t, delta):  # resign.csv: Age,Star Level,Chance (percent)
    def e(f):
        if len(f) >= 3:
            try:
                c = int(f[2])
            except ValueError:
                return
            if c > 0:
                f[2] = str(min(99, max(1, c + delta)))
    return _each_row(t, e)


def _retire(t, x):  # retire.csv: Age,SL1..SL5 (percent a year); 45, where everyone retires, kept
    def e(f):
        try:
            if int(f[0]) >= 45:
                return
        except ValueError:
            return
        for i in range(1, len(f)):
            if f[i].strip():
                f[i] = str(min(100, max(0, int(int(f[i]) * x + 0.5))))
    return _each_row(t, e)


# (around 58/27/10/3.5/1.5, what the retired players they replace average: dynasty_data.cpp has the same)
ROOKIE_SHARES = {1: (0.51, 0.285, 0.13, 0.05, 0.025), 2: (0.44, 0.30, 0.155, 0.07, 0.035), 3: (0.66, 0.24, 0.07, 0.02, 0.01)}


def _rookies(t, level):  # star.csv: position,distro,1..5 (the header line kept)
    out = []
    for i, line in enumerate(t.split("\n")):
        cr = line.endswith("\r")
        body = line[:-1] if cr else line
        f = body.split(",")
        if i and body and len(f) >= 7:
            f[2:7] = [_num(v) for v in ROOKIE_SHARES[level]]
            body = ",".join(f)
        out.append(body + ("\r" if cr else ""))
    return "\n".join(out)


def _edit_big(big, edits):
    """a BIG's entries given new text by edits {lower-case name: function}; (bytes, [names]) """
    out, names = [], []
    for n, d in S.read_big(big):
        fn = edits.get(n.lower())
        if fn:
            text = S.unpacked(d).decode("latin-1")
            new = fn(text).encode("latin-1")
            d = S.refpack(new) if d[1:2] == b"\xfb" else new
            names.append(n.lower())
        out.append((n, d))
    return S.write_big(out), names


def dynasty_files(o, read, has):
    """{disc path: (bytes, what)} for development, aging, retirement, rookies and re-signing"""
    files = {}
    up, down = (o.get("dev_speed") or 100) / 100, (o.get("aging") or 100) / 100
    tilt = (min(130, max(70, o.get("dev_balance") or 100)) - 100) / 100  # (over 100: pitchers develop more, hitters less)
    if (up != 1 or down != 1 or tilt) and has(PROGRESS):
        data, names = _edit_big(read(PROGRESS), {n: (lambda t, x=x: _development(t, up * (1 + x), down * (1 - x / 2)))
                                                 for n, x in (("progbadj.csv", -tilt), ("progpadj.csv", tilt))})
        if names:
            files[PROGRESS] = (data, ", ".join(z for z in (
                f"development {round(up * 100)}%, aging {round(down * 100)}%" if up != 1 or down != 1 else "",
                f"league balance, {'pitchers' if tilt > 0 else 'hitters'} +{abs(round(tilt * 100))}%" if tilt else "") if z))
    retire, q = (o.get("retirement") or 100) / 100, o.get("rookie_quality") or 0
    ed, what = {}, []
    if retire != 1:
        ed["retire.csv"] = lambda t: _retire(t, retire)
        what.append(f"retirement {round(retire * 100)}%")
    if q in ROOKIE_SHARES:
        ed["star.csv"] = lambda t: _rookies(t, q)
        what.append({1: "better rookies", 2: "much better rookies", 3: "weaker rookies"}[q])
    if ed and has(ROOKIE):
        data, names = _edit_big(read(ROOKIE), ed)
        if names:
            files[ROOKIE] = (data, ", ".join(what))
    delta = (o.get("resign_chance") or 100) - 100
    if delta and has(RESIGN):
        files[RESIGN] = (_resign(read(RESIGN).decode("latin-1"), delta).encode("latin-1"),
                         f"re-signing {'+' if delta > 0 else ''}{delta} points")
    return files


def prepare(o, read, has):
    """{disc path: (bytes, what)} for the files that change: read(path) gives the disc's, has(path) says it's there"""
    files = {}
    for key, (src, name) in sorted((o.get("mods") or {}).items()):
        if has(key) and key not in ("start.dol", "system.cnf") and not key.startswith("slus_"):
            # (a schedule or tuning below is made from the mod's file, when there's one)
            with open(src, "rb") as f:
                files[key] = (f.read(), f"mod {name}: {key}")
    if o.get("schedule"):
        base = files[SCHEDULE][0] if SCHEDULE in files else read(SCHEDULE)
        files[SCHEDULE] = (new_schedule(base, o["schedule"]),
                           f"the schedule: {o['games']} games a team, all three dynasty years")
    for key, item in dynasty_files(o, lambda k: files[k][0] if k in files else read(k), has).items():
        files[key] = item
    if o.get("goals") or o.get("tuning"):
        base = files[DATAFILE][0] if DATAFILE in files else read(DATAFILE)
        data, what = _datafile(base, o)
        if data is not None:
            files[DATAFILE] = (data, "; ".join(what))
    return files


def _record(platform, done, o):
    import datetime
    import json
    return {"tool": "MVP05-Plus Console Patcher", "platform": platform,
            "when": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "games": o.get("games"),
            "done": [d for d in done if not d.endswith("(already)")]}


def read_record(path):
    """what the Console Patcher did to this disc image or Xbox folder (a dict), or None"""
    import json
    try:
        if os.path.isdir(path):
            with open(os.path.join(path, RECORD_FILE), encoding="utf-8") as f:
                return json.load(f)
        with open(path, "rb") as f:
            f.seek(0, 2)
            end = f.tell()
            if end < 24:
                return None
            f.seek(end - 20)
            tail = f.read(20)
            if tail[4:] != RECORD_MAGIC:
                return None
            n = struct.unpack("<I", tail[:4])[0]
            if n > 1 << 20 or n > end:
                return None
            f.seek(end - 20 - n)
            return json.loads(f.read(n).decode("utf-8"))
    except (OSError, ValueError):
        return None


def patch(path, dest, options, progress=None):
    """Patches a copy of the image at path into dest (or the Xbox folder path itself, dest None). [what was done]"""
    import json
    platform = detect(path)
    o, notes = plan(platform, options)
    if not o:
        raise PatchError("nothing to change: pick a schedule or an option")
    if os.path.isdir(path):
        return notes + _patch_folder(path, o, platform)
    if not dest or os.path.abspath(dest) == os.path.abspath(path):
        raise PatchError("pick where the patched copy goes (your original stays as it is)")
    if read_record(path):
        raise PatchError(ALREADY)
    with open_target(path)[1] as disc:  # (checks it's MVP 2005 first)
        have = set(disc.files())
        files = prepare(o, disc.read, lambda k: k in have)
    if not files and not code_changes(platform, o):
        raise PatchError("nothing on this disc to change: these are the game's original settings")
    _copy(path, dest + ".part", progress)
    done = []
    try:
        with open(dest + ".part", "r+b") as f:
            f.seek(0, 2)
            size = f.tell()
            if platform == "gamecube":
                import gciso
                dol_at, dol_head = gciso.check(f)
                f.seek(dol_at + gciso._file_offset(dol_head, gciso.SEASON_AT))
                if struct.unpack(">I", f.read(4))[0] != gciso.LI_R3 | 162:
                    raise PatchError(ALREADY)
                try:
                    done += gciso._patch(f, dol_at, dol_head, code_changes(platform, o))
                except gciso.IsoError as e:
                    raise PatchError(str(e))
                entries, xb = _gc_entries(f), 0
            elif platform == "xbox":
                xb, entries = _xbox_entries(f, size)
                _, xbe_at, xbe_size = entries["default.xbe"]
                f.seek(xbe_at)
                head = f.read(0x1000)
                f.seek(xbe_at + xbe_offset(head, 0x19D1A3))
                if f.read(4) != struct.pack("<I", 162):
                    raise PatchError(ALREADY)
                todo = xbox_patches(o)
                if todo:
                    done += _patch_bytes(f, xbe_at, head, todo, xbe_offset)
            else:
                entries, xb = _iso_entries(f), 0
                elf = next((k for k in entries if k.startswith("slus_") and "." in k), None)
                if not elf:
                    raise PatchError("this PS2 disc has no SLUS program")
                _, elf_at, elf_size = entries[elf]
                f.seek(elf_at)
                head = f.read(0x100)
                f.seek(elf_at + ps2_offset(head, PS2_SEASON))
                if f.read(4) != _mw(0x240200A2):
                    raise PatchError(ALREADY)
                todo = ps2_patches(o)
                if todo:
                    done += _patch_bytes(f, elf_at, head, todo, ps2_offset)
            moved = 0
            for key, (data, what) in files.items():
                moved += _replace_file(f, platform, key, data, entries, xb)
                done.append(what)
            if moved:
                done.append(f"{moved} file{'s' if moved > 1 else ''} too big for {'its' if moved == 1 else 'their'} "
                            "place, added at the disc's end")
            rec = json.dumps(_record(platform, _tidy(done), o)).encode("utf-8")
            f.seek(0, 2)
            f.write(rec + struct.pack("<I", len(rec)) + RECORD_MAGIC)
        _verify(dest + ".part", platform, files)
        os.replace(dest + ".part", dest)
        done = _tidy(done)
    except BaseException:
        try:
            os.remove(dest + ".part")
        except OSError:
            pass
        raise
    return notes + done


def _copy(src, dst, progress):
    total = os.path.getsize(src)
    done = 0
    with open(src, "rb") as i, open(dst, "wb") as out:
        while True:
            b = i.read(D.CHUNK * 8)
            if not b:
                break
            out.write(b)
            done += len(b)
            if progress:
                progress(done, total)


def _verify(path, platform, files):
    """the patched image read back as a disc: its files as they were written"""
    opener = {"xbox": D.XboxImage, "gamecube": D.GameCubeImage, "ps2": D.Iso9660Image}[platform]
    with opener(path) as d:
        for key, (data, _) in files.items():
            if d.read(key) != data:
                raise PatchError(f"the patched disc's {key} didn't read back right; nothing was kept")


def _patch_folder(path, o, platform="xbox"):
    """an Xbox game folder patched where it is: each changed file kept first as <name>.orig (and put back from it
    before patching again, so the patches always start from the game's files)"""
    import json
    root = D.XboxFolder(path).path
    restore_folder(root)  # (last time's changes undone first)
    D.open_xbox(root).close()

    def full(rel):
        return os.path.join(root, *rel.split("/"))

    def read(rel):
        with open(full(rel), "rb") as f:
            return f.read()

    def keep(p):  # (a whole copy or none: it's what puts the file back)
        try:
            shutil.copyfile(p, p + ".keep")
            os.replace(p + ".keep", p + ".orig")
        except BaseException:
            if os.path.exists(p + ".keep"):
                os.remove(p + ".keep")
            raise

    lower = {}
    for d, _, fs in os.walk(root):
        for n in fs:
            rel = os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/")
            lower[rel.lower()] = rel
    files = prepare(o, lambda k: read(lower[k]), lambda k: k in lower)
    done = []
    try:
        todo = xbox_patches(o)
        if todo:
            p = full("default.xbe")
            keep(p)
            with open(p, "r+b") as f:
                head = f.read(0x1000)
                done += _patch_bytes(f, 0, head, todo, xbe_offset)
        for key, (data, what) in files.items():
            p = full(lower[key])
            keep(p)
            with open(p + ".new", "wb") as f:
                f.write(data)
            os.replace(p + ".new", p)
            done.append(what)
        with open(os.path.join(root, RECORD_FILE), "w", encoding="utf-8") as f:
            json.dump(_record(platform, _tidy(done), o), f, indent=1)
    except BaseException:  # (stopped partway, no room say: the files done so far put back)
        restore_folder(root)
        raise
    return _tidy(done)


def _tidy(done):
    """each change once, its parts ("(1 of 3)") as one"""
    import re
    return list(dict.fromkeys(re.sub(r" \(\d of \d\)$", "", d) for d in done))


def restore_folder(path):
    """an Xbox folder's files put back from their .orig copies; [files]"""
    root = D.XboxFolder(path).path
    back = []
    try:
        os.remove(os.path.join(root, RECORD_FILE))
    except OSError:
        pass
    for d, _, fs in os.walk(root):
        for n in fs:
            if n.endswith(".orig"):
                p = os.path.join(d, n)
                os.replace(p, p[:-5])
                back.append(os.path.relpath(p[:-5], root))
    return back


# ---------------------------------------------------------------- patch files to share (xdelta / VCDIFF)

def _crc(path, progress=None, what=0):
    import zlib
    c, done, total = 0, 0, os.path.getsize(path)
    with open(path, "rb") as f:
        while True:
            b = f.read(D.CHUNK * 8)
            if not b:
                return c & 0xFFFFFFFF
            c = zlib.crc32(b, c)
            done += len(b)
            if progress:
                progress(done, total)


def make_patch(original, patched, out, progress=None):
    """a patch file (xdelta3 reads it) turning the original disc into the patched copy; it names the original by its
    size and CRC-32 so it's only applied to the same disc"""
    import json
    import vcdiff
    head = {"mvp05plus": read_record(patched) or {}, "original_size": os.path.getsize(original),
            "original_crc32": format(_crc(original, progress), "08x"), "name": os.path.basename(patched)}
    try:
        vcdiff.make(original, patched, out + ".part", json.dumps(head).encode("utf-8"), progress)
        os.replace(out + ".part", out)
    except BaseException:
        try:
            os.remove(out + ".part")
        except OSError:
            pass
        raise
    return head


def patch_info(patch_file):
    """what a patch file says about itself (our JSON), or {} for another tool's"""
    import json
    import vcdiff
    try:
        return json.loads(vcdiff.app_header(patch_file).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    except vcdiff.VCDIFFError as e:
        raise PatchError(str(e))


def apply_patch(original, patch_file, out, progress=None):
    """the patched disc from the original and a patch file; PatchError when it's not the disc the patch is for"""
    import vcdiff
    info = patch_info(patch_file)
    if info.get("original_size") is not None:
        if os.path.getsize(original) != info["original_size"] or \
                format(_crc(original, progress), "08x") != info.get("original_crc32"):
            raise PatchError("this patch is for another copy of the disc (its size or checksum is different): use "
                             "the same dump as the person who made it, unchanged")
    if os.path.abspath(out) == os.path.abspath(original):
        raise PatchError("save the result as a new file (your disc stays as it is)")
    try:
        vcdiff.apply(original, patch_file, out + ".part", progress)
        os.replace(out + ".part", out)
    except BaseException as e:  # (no room for it, too: no part of a disc is left behind)
        try:
            os.remove(out + ".part")
        except OSError:
            pass
        if isinstance(e, vcdiff.VCDIFFError):
            raise PatchError(str(e))
        if isinstance(e, (IndexError, struct.error)):
            raise PatchError("the patch file is damaged")
        raise
    return info
