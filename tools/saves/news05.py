"""League News: a dynasty or owner mode save read as a newspaper, written as one HTML page for the browser.

What it reads (FORMAT_NOTES 3.2, 3.4, 3.5):
  the save     standings (post-roster table 0: [W][L] and [W][L] again per team, the record the sum of the two;
               checked against the schedule's results), the MLB schedule (date, both teams, runs, hits; the 5-bit
               field is the last inning's number, from 0, once a game is played), the last 30 trades, 60 roster
               moves and 32 injuries, the user's team (marker 4)
  your game    assets/data/database/database.big (as the Player of the Day reads it): names (the save's player keys
               are the database's ids; players the dynasty made itself have none there), each player's star power
               (0-4), salary (in $100,000s) and top prospect flag; team.dat's cities, names, leagues and divisions;
               org.dat's franchises and their farm teams

Nothing is written to the save. The headlines are ranked by a score: how big the players are x how much the teams'
places in the standings make it matter x what kind of news it is x how recent (WEIGHTS, to tune). The longer
stories behind them (trade stories, game stories, the deadline's winners and losers ...) are articles05's, each on its
own page.
"""
import collections
import json
import datetime
import html
import math
import os
import re
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
MARKER = b"\x0d\xf0\xef\xbe"
POST_ROSTER_KEY = b"\x6a\xbc\x3d\x69"
SCHED_CAPS = (2442, 2172, 2140, 2112)
DAY0 = datetime.date(1948, 1, 1)
DIVISIONS = ("AL West", "AL Central", "AL East", "NL West", "NL Central", "NL East")

# how much each kind of news weighs before the players, teams and days are counted in
WEIGHTS = dict(
    milestone=1.6,      # a career mark passed since the last edition, x its size
    series_won=4.0,     # a playoff series won (the World Series x1.5)
    trade=1.0,          # x the players on both sides
    trade_minors=0.25,  # a trade between two farm teams
    injury=0.8,         # x the player
    callup=0.45,        # a player sent up to a big-league club, x the player
    senddown=0.3,       # sent to a farm team
    no_hitter=2.2,
    long_game=0.6,      # 13 innings or more
    blowout=0.45,       # won by 10 or more
    streak=0.5,         # + 0.08 a game past 5
    first_place=0.9,    # a new division leader since the last day of games
    your_team=1.6,      # x anything about your team
    fade_days=14.0,     # news loses about two thirds of its weight in this many days
    trade_talk=0.35,    # a name on the trade block before the deadline, x the player
    clinch=2.6,         # a division or the wild card clinched
    award_race=1.0,     # an award race's leader, in the stretch run
    week=0.9,           # a league's players of the week
    all_star=2.2,       # the All-Star Game's result
    all_star_vote=0.8,  # the All-Star vote, a week at a time (mid-May to the game)
    award_won=3.0,      # a league's award winners, when the season's over
    on_pace=0.7,        # a season total's pace far past the usual, x how far
    contract_year=0.8,  # a free agent to be having a big year, in the stretch run, x the player
    eliminated=0.5,     # out of the race
)

# the trade deadline: July 31, MLB's (the game's "The Trade Deadline is in 2 Weeks" and "Today is the Trade
# Deadline!" messages); the deadline watch runs from mid-June and wraps up its deals for a week after
DEADLINE = (7, 31)
DEADLINE_FROM = (6, 15)
DEADLINE_WRAP_DAYS = 7


class NewsError(Exception):
    pass


LOC = ("assets", "data", "feeng.loc")
LOGOS = ("assets", "data", "frontend", "logos.big")  # l000.xsh ... : a team's 7 pictures, in the franchises' order


def _dxt3(data, w, h):
    """RGBA bytes from DXT3 blocks (SHPX picture kind 0x61): 8 bytes of 4-bit alpha, then a DXT1 colour block."""
    out = bytearray(w * h * 4)
    p = 0
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            blk = data[p:p + 16]
            p += 16
            c0, c1, idx = struct.unpack_from("<HHI", blk, 8)
            cs = []
            for c in (c0, c1):
                cs.append(((c >> 11 & 31) * 255 // 31, (c >> 5 & 63) * 255 // 63, (c & 31) * 255 // 31))
            cs += [tuple((2 * a + b) // 3 for a, b in zip(cs[0], cs[1])), tuple((a + 2 * b) // 3 for a, b in zip(cs[0], cs[1]))]
            for i in range(16):
                x, y = bx + i % 4, by + i // 4
                if x < w and y < h:
                    a = (blk[i // 2] >> (4 * (i & 1)) & 15) * 17
                    out[(y * w + x) * 4:(y * w + x) * 4 + 4] = bytes(cs[idx >> (2 * i) & 3] + (a,))
    return bytes(out)
# the injury kinds' text ids, in kind order (0 none ... 48, 49 a suspension): the table default.xbe's 0x1E03A0 builds
# (19700.. in order, but 23 "a bruised ankle" from 23753, and 49 "suspension" 17990)
INJURY_TEXT = [None] + list(range(19700, 19722)) + [23753] + list(range(19722, 19747)) + [17990]


def read_loc(data):
    """{text id: text} from an EA .loc file: LOCH, LOCI (count, then (id u16, index u16) pairs), LOCL (count, offsets
    from its start, UTF-16 strings)."""
    sec, o = {}, 0
    while o + 8 <= len(data):
        size = struct.unpack_from("<I", data, o + 4)[0]
        if size < 8:
            break
        sec[data[o:o + 4]] = data[o:o + size]
        o += size
    if b"LOCI" not in sec or b"LOCL" not in sec:
        raise NewsError("the game's text file isn't laid out as expected")
    li, ll = sec[b"LOCI"], sec[b"LOCL"]
    ids = [struct.unpack_from("<HH", li, 16 + 4 * i) for i in range(struct.unpack_from("<I", li, 8)[0])]
    texts = []
    for i in range(struct.unpack_from("<I", ll, 12)[0]):
        a = e = struct.unpack_from("<I", ll, 16 + 4 * i)[0]
        while ll[e:e + 2] not in (b"\0\0", b""):
            e += 2
        texts.append(ll[a:e].decode("utf-16-le", "replace"))
    return {i: texts[x] for i, x in ids if x < len(texts)}


def day(n):
    return DAY0 + datetime.timedelta(days=n - 1)


def newest_date(save):
    """The latest day it can be in the save: the day of the next game, however long the wait for it (a short season's
    All-Star break is weeks long, with trades every day of it), else the day after the last one. None with no games"""
    last = max((g["day"] for g in save["games"] if g["played"]), default=None)
    ahead = min((g["day"] for g in save["games"] if not g["played"] and (last is None or g["day"] > last)), default=None)
    return ahead if ahead is not None else last + 1 if last is not None else None


# ---- your game's database --------------------------------------------------------------------------------------
class Database:
    """Names and teams from the installed game's database.big (nothing of EA's is shipped)."""

    def __init__(self, root):
        import sys
        inst = os.path.join(os.path.dirname(HERE), "installer")
        if inst not in sys.path:
            sys.path.insert(0, inst)
        import potd
        path = os.path.join(root, *potd.DB)
        if not os.path.isfile(path):
            raise NewsError("the game isn't installed here (no database.big): League News reads names from it")
        self.root = root
        self.save_pos = {}  # positions and birth dates from the save, for the players the dynasty made (build sets them)
        self.save_code = {}  # every player's position code as the save lists it (a move made in the game; build sets it)
        self.save_second = {}  # (and his secondary position: build sets it)
        self.save_born = {}
        self.recycled = set()
        with open(path, "rb") as f:
            d = potd._big_dir(f)

            def rows(name):
                off, size = d[name]
                f.seek(off)
                text = potd._unpack(f.read(size)).decode("latin-1")
                return {int(k, 16) & 0xFFFFFFFF: v for k, v in potd._rows(text).items()}
            self.players, self.teams, orgs = rows("attrib.dat"), rows("team.dat"), rows("org.dat")
            # (each pitcher's stamina, column 2, and his pitches, five columns each from 3: kind, -, -, and two
            # ratings, the second the pitch's speed on the primary one: Wagner 97, Randy Johnson 98, Moyer 85)
            try:
                self.pitchers = rows("pitcher.dat")
            except (KeyError, ValueError):
                self.pitchers = {}
            # (every player's real career through 2004: for the ones who've retired since, gone from the save)
            self.real = {}
            try:
                for side, table, cols in (("bat", "career.dat", ((5, "home runs"), (4, "hits"), (6, "RBIs"),
                                                                 (8, "stolen bases"))),
                                          ("pit", "careerp.dat", ((6, "wins"), (8, "saves"), (9, "strikeouts")))):
                    for k, v in rows(table).items():
                        self.real.setdefault(k, {}).update({lb: int(v.get(c) or 0) for c, lb in cols})
            except (KeyError, ValueError):
                self.real = {}
            # the 2005 rosters: a player's team when the save's own news doesn't say where he went
            team_of = {int(r[1], 16) & 0xFFFFFFFF: int(r[0], 16) & 0xFFFFFFFF
                       for r in rows("roster.dat").values() if r.get(0) and r.get(1)}
        self.franchises = sorted((k for k, v in orgs.items() if v.get(5) == "1"),
                                 key=lambda k: int(self.teams.get(k, {}).get(6, 99) or 99))
        self.injuries = {}  # kind -> "a pulled hamstring": from the game's text file, when it's there
        try:
            with open(os.path.join(root, *LOC), "rb") as f:
                text = read_loc(f.read())
            self.injuries = {k: text[t] for k, t in enumerate(INJURY_TEXT) if t in text}
        except (OSError, NewsError, struct.error):
            pass
        self.org_of, self.levels = {}, {}
        for k in self.franchises:
            self.org_of[k] = k
            for c, lv in ((2, "AAA"), (3, "AA"), (4, "A")):
                v = orgs[k].get(c)  # (org.dat's team ids are written in decimal)
                if v and v.isdigit() and int(v):
                    self.org_of[int(v)] = k
                    self.levels[int(v)] = lv
        # (not the All-Star, Legends or Heroes teams: a club's or one of its farm teams')
        self.team_of = {p: t for p, t in team_of.items() if t in self.org_of}
        self._all = (self.players, self.pitchers, self.team_of)

    def bind(self, save):
        """The database as this save's players are: each winter the game gives the keys of players who retired (and
        of undrafted ones it lets go) to the new draft class, so a key the database has can be someone else in the
        save (Tim Wakefield's, Matt Wall's by 2009: 970 of them two seasons in). Those keys are left out of the
        database's tables here, so the save's own record (name, birth date, position) tells who he is."""
        players, pitchers, team_of = self._all
        born, names = save.get("born") or {}, save.get("names") or {}
        self.recycled = {k for k, p in players.items()
                         if k in born and born[k] != int(p.get(45) or 0) and k in names}
        if self.recycled:
            self.players = {k: v for k, v in players.items() if k not in self.recycled}
            self.pitchers = {k: v for k, v in pitchers.items() if k not in self.recycled}
            self.team_of = {k: v for k, v in team_of.items() if k not in self.recycled}
        else:
            self.players, self.pitchers, self.team_of = players, pitchers, team_of

    def name(self, key):
        p = self.players.get(key)
        return " ".join(f"{p.get(0, '')} {p.get(1, '')}".split()) if p else None

    def short(self, key):
        return self.teams.get(key, {}).get(3) or "?"

    def club(self, key):
        t = self.teams.get(key, {})
        return t.get(2) or t.get(1) or "?"

    def city(self, key):
        return self.teams.get(key, {}).get(1) or "?"

    def logo(self, key, big=False):
        """The team's logo from the game's logos.big, as a data: URL of a PNG (64 or 128 pixels), or "" """
        cache = self.__dict__.setdefault("_logos", {})
        if (key, big) in cache:
            return cache[(key, big)]
        url = ""
        try:
            import base64
            import io
            import potd
            from PIL import Image
            i = self.franchises.index(key)
            with open(os.path.join(self.root, *LOGOS), "rb") as f:
                off, size = potd._big_dir(f)[f"l{i:03d}.xsh"]
                f.seek(off)
                u = potd._unpack(f.read(size))
            for n in range(struct.unpack_from("<I", u, 8)[0]):
                if u[16 + 8 * n:17 + 8 * n] == (b"a" if big else b"i"):
                    o = struct.unpack_from("<I", u, 20 + 8 * n)[0]
                    w, h = struct.unpack_from("<HH", u, o + 4)
                    if u[o] == 0x61:
                        buf = io.BytesIO()
                        im = Image.frombytes("RGBA", (w, h), _dxt3(u[o + 16:], w, h))
                        if big:  # (the game's 128 pixels, resampled to 192 so the browser shrinks it, not stretches)
                            im = im.resize((w * 3 // 2, h * 3 // 2), Image.LANCZOS)
                        kind = "png"
                        if big:  # (WebP keeps the page small; PNG when this Pillow can't write it)
                            try:
                                im.save(buf, "WEBP", quality=90, method=4)
                                kind = "webp"
                            except (OSError, KeyError, ValueError):
                                buf = io.BytesIO()
                        if kind == "png":
                            im.save(buf, "PNG", optimize=True)
                        url = f"data:image/{kind};base64," + base64.b64encode(buf.getvalue()).decode()
                    break
        except Exception:  # (no logos, or a picture this doesn't read: the page goes without)
            url = ""
        cache[(key, big)] = url
        return url

    def badge(self):
        """The game's badge (the MVP Baseball 2005 title image in your default.xbe), as a data: URL, or "" """
        if "_badge" not in self.__dict__:
            self._badge = ""
            try:
                import base64
                import io
                import title_icon
                with open(os.path.join(self.root, "assets", "default.xbe"), "rb") as f:
                    im = title_icon.title_image(f.read())
                buf = io.BytesIO()
                im.save(buf, "PNG", optimize=True)
                self._badge = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
            except Exception:  # (no disc's xbe here: the header goes without)
                pass
        return self._badge

    def team_at(self, i):
        """The team in roster block i of a save (and a history row's team byte): the database's teams in their art
        ids' order, the 30 franchises first (checked on the KCR dynasty's rosters)."""
        if "_by_art" not in self.__dict__:
            self._by_art = sorted(self.teams, key=lambda k: int(self.teams[k].get(6, 999) or 999))
        return self._by_art[i] if 0 <= i < len(self._by_art) else None

    def injury(self, kind):
        """The injury's name (from the game's text, when it's read), or "" """
        return self.injuries.get(kind, "")

    def full(self, key):
        """ "Kansas City Royals" """
        t = self.teams.get(key, {})
        return " ".join(f"{t.get(1, '')} {t.get(2, '')}".split()) or "?"

    def level(self, key):
        """AAA, AA, A for a farm team, "" for a big-league club."""
        org = self.org_of.get(key)
        return "" if org in (None, key) else self.levels.get(key, "")

    def farm(self, key):
        """ "Omaha (AAA)" for a farm team, the full name for a big-league club."""
        lv = self.level(key)
        return f"{self.city(key)} ({lv})" if lv else self.full(key)

    def named(self, key):
        """ "the Omaha Royals (Kansas City Royals, AAA)", "the Kansas City Royals" """
        lv = self.level(key)
        return f"the {self.full(key)}" + (f" ({self.full(self.org_of[key])}, {lv})" if lv else "")

    def tag(self, key):
        """ "KC" for a big-league club, "Omaha, AAA" for a farm team """
        lv = self.level(key)
        return f"{self.city(key)}, {lv}" if lv else self.short(key)

    def pos(self, key):
        """RHP, LHP, C, 1B ... OF, DH, or "" when the database doesn't have him."""
        p = self.players.get(key)
        if not p:
            return self.save_pos.get(key, "")  # (a player the dynasty made: his save record's)
        code = listed_code(self, key)
        if code in (0, 10):
            return "LHP" if p.get(4) == "1" else "RHP"
        return {1: "C", 2: "1B", 3: "2B", 4: "3B", 5: "SS", 6: "OF", 7: "OF", 8: "OF", 9: "DH"}.get(code, "")

    def importance(self, key):
        """0..1.3: star power, salary and top prospect flag (a player the dynasty made: 0.15); the current one
        (current_skill: this season's ratings, recent seasons' numbers and his pay now) once build has set it."""
        cur = getattr(self, "current", None)
        if cur and key in cur:
            return cur[key]
        p = self.players.get(key)
        if not p:
            return 0.15
        star = int(p.get(42) or 0) / 4
        pay = min(int(p.get(40) or 0) / 150, 1)
        return 0.1 + 0.55 * star + 0.35 * pay + 0.3 * int(p.get(43) or 0)

    def age(self, key, ref):
        """His age on the date ref (from the birth date, column 45: days from 1948-01-01), or None"""
        p = self.players.get(key)
        try:  # (the save record's birth date first: a dynasty's new player has a retired one's key, and his row)
            days = self.save_born.get(key) if getattr(self, "save_born", None) and self.save_born.get(key) else \
                (int(p.get(45) or 0) if p else 0)
            born = DAY0 + datetime.timedelta(days=days)
        except (TypeError, ValueError):
            return None
        if born == DAY0:
            return None
        return ref.year - born.year - ((ref.month, ref.day) < (born.month, born.day))

    def salary(self, key):
        p = self.players.get(key)
        return int(p.get(40) or 0) * 100_000 if p else 0


# ---- the save ---------------------------------------------------------------------------------------------------
def _wire(x, end):
    """The last 30 trades (each side: a team and the players it gave up) and 60 roster moves, after the schedules"""
    tc, mc = struct.unpack_from("<II", x, end)
    if tc > 30 or mc > 60:
        raise NewsError("this save's trades aren't where they should be")
    trades = []
    for i in range(tc):
        r = x[end + 12 + 42 * i:end + 54 + 42 * i]
        sides = []
        for s in (0, 20):
            keys = struct.unpack_from("<3I", r, s)
            sides.append(dict(team=struct.unpack_from("<I", r, s + 16)[0], players=list(keys[:min(r[s + 12], 3)])))
        trades.append(dict(day=struct.unpack_from("<H", r, 40)[0], sides=sides))
    moves = [dict(zip(("player", "team", "day"), struct.unpack_from("<IIH", x, end + 1272 + 10 * i)))
             for i in range(mc)]
    return trades, moves


def read_wire(data):
    """Only what the transactions need from a save (quick, for the game's backups): dict(name, kind, user, last
    (the newest played game's day), first (its schedule's first day), trades, moves)."""
    name, kind, x = _payload(data)
    marks = [m.start() for m in re.finditer(re.escape(MARKER), x)]
    if len(marks) < 6:
        raise NewsError("this save's sections aren't where they should be")
    p = marks[2] + 4
    last, first = 0, None
    scores = []
    for i in range(min(struct.unpack_from("<I", x, p)[0], SCHED_CAPS[0])):
        e = x[p + 4 + 28 * i:p + 32 + 28 * i]
        dn, bf = struct.unpack_from("<HH", e, 0)
        first = dn if first is None else min(first, dn)
        if bf >> 11:
            last = max(last, dn)
            scores.append(dict(day=dn, home=struct.unpack_from("<I", e, 4)[0], away=struct.unpack_from("<I", e, 16)[0],
                               played=True, hr=e[8], ar=e[20]))
    trades, moves = _wire(x, p + 16 + 28 * sum(SCHED_CAPS))
    user = struct.unpack_from("<I", x, marks[len(marks) - 3] + 8)[0] if len(marks) in (7, 9) else None
    return dict(name=name, kind=kind, user=user, last=last, first=first, trades=trades, moves=moves, games=scores)


def same_run(older, newer):
    """whether an earlier save's games are this one's past: False when a game both have played ended otherwise (the
    dynasty went back to an older save and was played on again, so the two can't be compared). True when they share
    no games (another season's, or the playoffs')"""
    res = lambda sv: collections.Counter((g["day"], g["home"], g["away"], g["hr"], g["ar"]) for g in sv["games"]
                                         if g["played"] and g["home"] != g["away"])
    old, new = res(older), res(newer)
    days = {(q[0], q[1], q[2]) for q in new}
    if not any(q[:3] in days for q in old):
        return True
    return not old - new


def whole_records(save, regular):
    """regular, a backup from this regular season, with the clubs' final records: the one before the postseason can be
    from July (the rest simulated without saving). Every game's win and loss is a pitcher's, by club, in the player
    history (the standings exactly, in every save checked). "whole": whether the backup has every game itself"""
    left = any(not g["played"] for g in regular["games"])
    rows = [r for rs in save["history"].values() for r in rs]
    year = max((r["year"] for r in rows), default=0)
    tot = {i: [0, 0] for i in regular["records"]}
    for r in rows:
        if r["year"] == year and not r["batter"] and r["team"] in tot:
            tot[r["team"]][0] += r["stats"]["w"]
            tot[r["team"]][1] += r["stats"]["l"]
    if left and sum(w for w, _ in tot.values()) == sum(l_ for _, l_ in tot.values()) and all(
            tot[i][0] >= v[0] and tot[i][1] >= v[1] for i, v in regular["records"].items()):
        regular = dict(regular, records={i: tuple(v) for i, v in tot.items()})
    return dict(regular, whole=not left)


def with_backups(root, save):
    """save, its trades and roster moves joined by the ones in the game's backups of it (save backups/<time>/E/
    UDATA/45410056/<its folder>: the game copies the saves each time it starts, keeping the newest 30), so the
    transactions go back further than the save's own 30 and 60. A backup counts when it's the same dynasty: the
    same folder (name and kind), the same club and no further on. save["from_backups"]: how many were read."""
    import saves05 as S5
    files_ = S5.backup_files(root, S5.folder_id(save["name"], save["kind"]))  # (from before a rename too)
    newest = max((g["day"] for g in save["games"] if g["played"]), default=None)
    # each trade once (its day and everyone in it, whichever side a copy lists first), each move once (who, where,
    # when): the save's own first, then what only the backups have
    seen_t, seen_m, trades, moves, used = set(), set(), [], [], 0
    files = []  # (each backup of this dynasty: (its newest game's day, its path), for the trades' snapshots)

    def take(b):
        for t in b["trades"]:
            key = (t["day"], tuple(sorted(k for sd in t["sides"] for k in sd["players"])))
            if key not in seen_t:
                seen_t.add(key)
                trades.append(t)
        for m in b["moves"]:
            key = (m["player"], m["team"], m["day"])
            if key not in seen_m:
                seen_m.add(key)
                moves.append(m)
    take(save)
    prev = None  # the newest backup from before the newest game: the "previous edition"
    # in the regular season: the newest backup from last season (else from the spring, before the first game), for
    # the ratings before this season's changes (the scouts' reports; how a player looks against last year)
    start = min((g["day"] for g in save["games"]), default=None)
    in_season = start is not None and not in_postseason(save)  # (the spring too: the winter's contracts)
    before = None
    week = None  # the backup nearest a week before the newest game (players of the week)
    for _, f in files_:
        try:
            with open(f, "rb") as fh:
                b = read_wire(fh.read())
        except (OSError, NewsError, struct.error):
            continue
        # (further on: a newer game played, or none yet in a schedule that starts later, as when the playoffs begin)
        now_ = newest or start or 0  # (no game played yet: its opening day)
        if b["user"] != save["user"] or b["kind"] != save["kind"] or (
                now_ and (b["last"] > now_ or not b["last"] and (b["first"] or 0) > now_)):
            continue
        if not same_run(b, save):  # (a run of the dynasty he went back from)
            continue
        used += 1
        take(b)
        files.append((b["last"], f))
        if in_season and b["last"] < start:  # (last season's beats a spring one: the changes may come at either)
            mine = (1 if b["last"] else 0, b["last"])
            if before is None or mine > before[0]:
                before = (mine, f)
        if newest and b["last"] < newest and (prev is None or b["last"] >= prev[0]):
            prev = (b["last"], f)
        if newest and WEEK_DAYS[0] <= newest - b["last"] <= WEEK_DAYS[1] and \
                (week is None or abs(newest - b["last"] - 7) < abs(newest - week[0] - 7)):
            week = (b["last"], f)
    out = dict(save, trades=trades, moves=moves, from_backups=used, prev=None, regular=None, week=None,
               ratings_before=None, contracts_before=None, pitch_ratings_before=None, rosters_before=None,
               backups=files)
    if before:  # (the ratings, for the scouts; the contracts, for the winter's re-signings and extensions)
        try:
            with open(before[1], "rb") as fh:
                r, cts, pr_, nm_, ros_ = read_before(fh.read())
            # (a player key the game gave a new player over the winter, in place of one who retired: not the same man,
            # nothing to compare)
            same = lambda d_: {k: v for k, v in (d_ or {}).items() if nm_.get(k) == save["names"].get(k)}
            r, cts, pr_ = same(r), same(cts), same(pr_)
            # (and not the players changed in the Save Editor since that backup: the editor's, not the game's)
            eds = read_ledger(root, save).get("edits") or {}
            r = {k: v for k, v in r.items() if (eds.get(str(k)) or {}).get("ratings", -1) < before[0][1]}
            pr_ = {k: v for k, v in pr_.items() if (eds.get(str(k)) or {}).get("ratings", -1) < before[0][1]}
            cts = {k: v for k, v in cts.items() if "contract" not in (eds.get(str(k)) or {})}
            out["ratings_before"] = r or None
            out["pitch_ratings_before"] = pr_ or None
            # (contracts only from last season's: a spring backup's are this season's own, nothing to compare)
            out["contracts_before"] = (cts or None) if before[0][0] == 1 else None
            # (and where each was then: a new deal on a new club isn't his old club's extension)
            out["rosters_before"] = ros_ if out["contracts_before"] else None
        except (OSError, NewsError, struct.error):
            pass
    if week:
        try:
            with open(week[1], "rb") as fh:
                out["week"] = read_save(fh.read())
        except (OSError, NewsError, struct.error):
            pass
    if in_postseason(save):  # the newest backup from the regular season: its standings, schedule and races
        for _, f in reversed(files_):
            try:
                with open(f, "rb") as fh:
                    b = read_save(fh.read())
            except (OSError, NewsError, struct.error):
                continue
            post_year = day(min(g["day"] for g in save["games"])).year
            if b["user"] == save["user"] and b["kind"] == save["kind"] and not in_postseason(b) and \
                    any(g["played"] for g in b["games"]) and \
                    day(max(g["day"] for g in b["games"] if g["played"])).year == post_year:  # (this season's)
                out["regular"] = whole_records(save, b)
                break
    if prev:
        try:
            with open(prev[1], "rb") as fh:
                out["prev"] = read_save(fh.read())
        except (OSError, NewsError, struct.error):
            pass
    return out


def _payload(data):
    import sys
    lib = os.path.join(HERE, "mvp05", "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import containers as C
    try:
        m = C.parse_xbox(data)
    except Exception as e:
        raise NewsError(f"that isn't an MVP 2005 Xbox save ({e})")
    if m.get("typ") not in ("Dynasty", "Owner Mode"):
        import dynasty05 as DY
        raise NewsError(f"that's {DY.a_kind(m.get('typ'))} save: League News reads dynasties and owner modes")
    return m["name"], m["typ"], m["payload"]


def in_postseason(save):
    """The schedule holds only the playoff games then (41 at most: two rounds of 5 and two of 7, four series each
    for the first round): a season's shortest is 12 games a team, 180 in all. The standings then are the playoffs'
    records (0-0 before the first game)."""
    return 0 < len(save["games"]) <= 41


def trade_deadline_on(x):
    """the dynasty's Trade Deadline setting (payload 0xF8, the options object's field 0x1D8: FORMAT_NOTES); True when
    the payload is too short to say"""
    return len(x) < 0xFC or struct.unpack_from("<I", x, 0xF8)[0] != 0


def read_save(data):
    """{name, kind, records {index: (W, L)}, games [...], trades, moves, injuries, user} from an Xbox save."""
    name, kind, x = _payload(data)
    marks = [m.start() for m in re.finditer(re.escape(MARKER), x)]
    if len(marks) < 6:
        raise NewsError("this save's sections aren't where they should be")
    q = x.find(POST_ROSTER_KEY, 0x12000)
    if q < 0:
        raise NewsError("couldn't find the standings in this save")
    records = {i: (x[q + 4 + 4 * i] + x[q + 6 + 4 * i], x[q + 5 + 4 * i] + x[q + 7 + 4 * i]) for i in range(30)}
    p = marks[2] + 4
    n = struct.unpack_from("<I", x, p)[0]
    if n > SCHED_CAPS[0]:
        raise NewsError("this save's schedule isn't laid out as expected")
    games = []
    for i in range(n):
        e = x[p + 4 + 28 * i:p + 32 + 28 * i]
        dn, bf = struct.unpack_from("<HH", e, 0)
        # the home team first (+4, its line +8..+15), the visitors second (+16, +20..+27): checked, a home team ahead
        # after the top of the 9th has no bottom of it in every game (270 of 270), and the playoffs' higher seeds host
        g = dict(day=dn, home=struct.unpack_from("<I", e, 4)[0], away=struct.unpack_from("<I", e, 16)[0],
                 played=bool(bf >> 11), innings=(bf >> 11) + 1 if bf >> 11 else 0)
        if g["home"] == g["away"]:  # a playoff game a series didn't need (both teams 0, marked played)
            continue
        if g["played"]:
            g.update(hr=e[8], hh=e[9], ar=e[20], ah=e[21], he=e[10] & 15, ae=e[22] & 15,
                     hline=_line(e[10:15]), aline=_line(e[22:27]))
        games.append(g)
    end = p + 16 + 28 * sum(SCHED_CAPS)
    trades, moves = _wire(x, end)
    # the game's news list (32 events, FORMAT_NOTES 3.5): kept for when its kinds are known
    feed = []
    for i in range(min(struct.unpack_from("<I", x, end + 1872)[0], 32)):
        k, a, _, w, d1, _ = struct.unpack_from("<IIIIHH", x, end + 1876 + 20 * i)
        feed.append(dict(key=k, value=a, kind=(w >> 2) & 0x3F, word=w, day=d1))
    names, hurt, contracts, (positions, born, codes, second, prospect, speed, fielding, star, status, mood_fields) = \
        _players(x)
    expect = {i: (struct.unpack_from("<I", x, 0x1B3F + 60 * i + 12)[0] >> 29) & 7 for i in range(30)}  # (each club's
    # expectation, the team record's field 0x37: team_part())
    rosters = _rosters(x)
    ratings = _ratings(x)
    pitch_ratings = _pitch_ratings(x)
    blocks = _trade_blocks(x)
    staff = _staff(x)
    pitch_now = _pitch_now(x)
    clubs = _club_state(x)
    all_stars = _all_stars(x)
    placed, listed = _placed(x)
    # (on a bonus team alone and with no contract: a free agent, as the game has him: the CPU clubs sign them)
    placed = {k: i for k, i in placed.items() if i not in BONUS_TEAMS or k in LEGENDS or k in contracts}
    history = _history(x, marks)
    careers = _careers(x)
    user = None
    if len(marks) in (7, 9):  # the user section: marker 4 in a dynasty, 6 in an owner mode (budget05 reads it too)
        user = struct.unpack_from("<I", x, marks[len(marks) - 3] + 8)[0]
    return dict(name=name, kind=kind, records=records, games=games, trades=trades, moves=moves, hurt=hurt, blocks=blocks,
                names=names, rosters=rosters, placed=placed, listed=listed, feed=feed, user=user, history=history,
                careers=careers, contracts=contracts, positions=positions, born=born, pos_codes=codes, sec_codes=second, prospects=prospect, stars=star, status=status, mood_fields=mood_fields, expect=expect, speeds=speed, fielding=fielding, ratings=ratings, pitch_ratings=pitch_ratings, staff=staff, pitch_now=pitch_now, clubs=clubs, all_stars=all_stars,
                trade_deadline=trade_deadline_on(x))


def _line(b):
    """A side's runs by inning (FORMAT_NOTES 3.4): nine slots, innings 1-8 and then the last inning played (the 9th, or
    the last of an extra-inning game; the innings between are the total less all nine). The high nibble of the first
    byte (its low nibble is the errors), then two a byte, low nibble first (bitfields on the little-endian Xbox; the
    GameCube's are swapped). Checked: every extra-inning game is tied going into its last inning."""
    return [b[0] >> 4] + [v for c in b[1:5] for v in (c & 15, c >> 4)]


def _bits(w, widths):
    out, sh = [], 0
    for b in widths:
        out.append((w >> sh) & ((1 << b) - 1))
        sh += b
    return out


def _history(x, marks):
    """Each player's season rows (FORMAT_NOTES 3.6: the player history, marker 5 in a dynasty): {key: [row]}, a row
    {year, team (franchise index), batter, stats}. This season's row is the season so far, as the game's League
    Leaders show it (checked against them on the KCR dynasty):
      batter   word 0 (10,8,7,7): AB, G, SB, CS;  word 1 (9,8,8,7): H, RBI, R, HR;  word 2 (9,8,8,7): TB, SO,
               BB (with HBP), SF (the dynasty's seasons only: the real ones before 2005 have zeros there)
      pitcher  word 0 (8,8,9,7): ER, BB, SO, G;  word 1 (9,2,6,6,9): IP, thirds, W, L, -;  word 2 (7,25): SV"""
    for i in range(len(marks) - 1):  # (the marker whose groups run exactly to the next one)
        p = marks[i] + 4
        try:
            n = struct.unpack_from("<I", x, p)[0]
            if not 100 < n < 4000:
                continue
            q, out = p + 4, {}
            for _ in range(n):
                k, c = struct.unpack_from("<IB", x, q)
                rows = []
                for j in range(c):
                    yr, team, flags = struct.unpack_from("<HBB", x, q + 9 + 20 * j)
                    w = struct.unpack_from("<3I", x, q + 13 + 20 * j)
                    if flags & 3 == 1:
                        a, b, c2 = _bits(w[0], (10, 8, 7, 7)), _bits(w[1], (9, 8, 8, 7)), _bits(w[2], (9, 8, 8, 7))
                        st = dict(ab=a[0], g=a[1], sb=a[2], cs=a[3], h=b[0], rbi=b[1], r=b[2], hr=b[3], tb=c2[0],
                                  so=c2[1], bb=c2[2], sf=c2[3])
                    else:
                        a, b, c2 = _bits(w[0], (8, 8, 9, 7)), _bits(w[1], (9, 2, 6, 6, 9)), _bits(w[2], (7, 25))
                        st = dict(er=a[0], bb=a[1], so=a[2], g=a[3], outs=3 * b[0] + b[1], w=b[2], l=b[3], sv=c2[0])
                    rows.append(dict(year=yr, team=team, batter=flags & 3 == 1, stats=st))
                out[k] = rows
                q += 5 + 20 * c
            if q == marks[i + 1]:
                return out
        except struct.error:
            continue
    return {}


def obp(s):
    d = s["ab"] + s["bb"] + s["sf"]
    return (s["h"] + s["bb"]) / d if d else 0.0


def slg(s):
    return s["tb"] / s["ab"] if s["ab"] else 0.0


def rate3(v):
    """.345, 1.092"""
    t = f"{v:.3f}"
    return t[1:] if t.startswith("0") else t


def league_norms(history, db, first=2005):
    """{(year, 0 AL / 1 NL): dict(obp, slg, era)}: each league's totals by season, from every big-leaguer's row (the
    dynasty's seasons: the real ones before it hold only the players still in the game, and no walks)."""
    tot = collections.defaultdict(collections.Counter)
    for rows in history.values():
        for r in rows:
            if r["year"] < first or r["team"] >= len(db.franchises):
                continue
            league = int(db.teams.get(db.franchises[r["team"]], {}).get(4, -1))
            tot[(r["year"], league)].update({("b_" if r["batter"] else "p_") + k: v for k, v in r["stats"].items()})
    out = {}
    for key, t in tot.items():
        b = {k[2:]: v for k, v in t.items() if k.startswith("b_")}
        b = collections.Counter(b)
        out[key] = dict(obp=obp(b) if b["ab"] else 0, slg=slg(b) if b["ab"] else 0,
                        era=27 * t["p_er"] / t["p_outs"] if t["p_outs"] else 0)
    return out


def ops_plus(s, norm):
    """100 x (OBP / the league's + SLG / the league's - 1), or None (no league line, no at-bats)"""
    if not norm or not norm["obp"] or not norm["slg"] or not s["ab"]:
        return None
    return round(100 * (obp(s) / norm["obp"] + slg(s) / norm["slg"] - 1))


def era_plus(s, norm):
    """100 x the league's ERA / his, or None (no innings, no earned runs)"""
    if not norm or not norm["era"] or not s["outs"] or not s["er"]:
        return None
    return round(100 * norm["era"] / (27 * s["er"] / s["outs"]))


# the awards: a position's worth over a season's 650 plate appearances, in runs (as the usual tables have it)
POSITION_RUNS = {"C": 10, "SS": 7, "2B": 3, "3B": 2, "OF": -2, "LF": -7, "CF": 3, "RF": -7, "1B": -10, "DH": -15}


def awards(save, db, stats, norms, most=10):
    """The award races by league: {0 AL / 1 NL: {"MVP"|"Cy Young"|"Rookie": [(key, team, why)]}}, best first.
    MVP: runs above average from OPS+ (x 0.11 a plate appearance), the position, some for HR and RBI and the
    club's record; Cy Young: runs saved against the league's ERA, wins and saves; Rookie: either, for the game's
    rookies (under 30, at most 30 big-league games before this season, 15 for a pitcher)."""
    if not stats:
        return {}
    games, year = stats["games"], stats["year"]
    # (the regular season's records: in the postseason the standings are the playoffs')
    rec = club_records_for_awards(save, db, stats)

    def pct(t):
        w, l_ = rec.get(t, (0, 0))
        return w / (w + l_) if w + l_ else 0.5

    def league(t):
        return int(db.teams.get(t, {}).get(4, -1))

    def hitter(k, x):
        norm = norms.get((year, league(x.team)))
        op = ops_plus(x, norm) if x["ab"] else None
        if op is None:
            return None
        pa = x["ab"] + x["bb"] + x["sf"]
        runs = (op - 100) / 100 * pa * 0.11 + POSITION_RUNS.get(db.pos(k), 0) * pa / 650
        why = (f"{rate3(x['h'] / x['ab'])}/{rate3(obp(x))}/{rate3(slg(x))}, {x['hr']} HR, {x['rbi']} RBI, "
               f"{op} OPS+")
        return runs, why

    def pitcher(k, x):
        norm = norms.get((year, league(x.team)))
        if not norm or not norm["era"] or not x["outs"]:
            return None
        runs = norm["era"] * x["outs"] / 27 - x["er"]
        era = 27 * x["er"] / x["outs"]
        ip = f"{x['outs'] // 3}.{x['outs'] % 3}"
        ep = era_plus(x, norm)
        ep = f", {ep} ERA+" if ep else ""  # (no earned runs: no ERA+)
        if x["sv"] >= 5 and x["outs"] < 2 * games.get(x.team, 0):
            why = f"{x['sv']} SV, {era:.2f} ERA{ep}, {ip} IP, {x['so']} K"
        else:
            why = f"{x['w']}-{x['l']}, {era:.2f} ERA{ep}, {ip} IP, {x['so']} K"
        return runs, why

    # rookies as the game has them (its award engine, FORMAT_NOTES): under 30, at most 30 big-league games before this
    # season (a pitcher 15)
    prior = collections.Counter()
    for k_, rs_ in save["history"].items():
        for r_ in rs_:
            if r_["year"] < year and r_["team"] < len(db.franchises):
                prior[(k_, "bat" if r_["batter"] else "pit")] += r_["stats"].get("g", 0)
    ref_ = datetime.date(year, 7, 1)

    def rookie(k, side, x):
        age = db.age(k, ref_)
        return (age is None or age < 30) and prior[(k, side)] <= (30 if side == "bat" else 15)

    out = {}
    for lg_ in (0, 1):
        mvp, cy, roy = [], [], []
        for k, x in stats["bat"].items():
            if league(x.team) != lg_ or not x["ab"]:
                continue
            v = hitter(k, x)
            if not v:
                continue
            runs, why = v
            q = x["ab"] >= 2.7 * games.get(x.team, 0)
            score = runs + 0.25 * x["hr"] + 0.08 * x["rbi"] + 30 * (pct(x.team) - 0.5)
            if q:
                mvp.append((score, k, x.team, why))
            if rookie(k, "bat", x) and x["ab"] + x["bb"] + x["sf"] >= 2 * games.get(x.team, 0):  # (the game's minimums)
                roy.append((runs + 0.25 * x["hr"] + 0.08 * x["rbi"], k, x.team, why))
        for k, x in stats["pit"].items():
            if league(x.team) != lg_ or not x["outs"]:
                continue
            v = pitcher(k, x)
            if not v:
                continue
            runs, why = v
            if x["outs"] >= games.get(x.team, 0) or x["sv"] >= 5:
                cy.append((runs + 0.6 * x["w"] + 0.35 * x["sv"], k, x.team, why))
            if rookie(k, "pit", x) and x["outs"] >= 1.5 * games.get(x.team, 0):  # (the game's minimums)
                roy.append((runs + 0.6 * x["w"] + 0.35 * x["sv"], k, x.team, why))
        out[lg_] = {name: [(k, t, why) for _, k, t, why in sorted(lst, key=lambda z: -z[0])[:most]]
                    for name, lst in (("MVP", mvp), ("Cy Young", cy), ("Rookie", roy))}
    return out


def season_stats(save, db):
    """This season's line for every player with one (the player history's rows of the newest year, FORMAT_NOTES 3.6):
    dict(year, last_season (no games yet this year: last season's rows), games {team: games played, or 162},
    bat {key: Counter}, pit {key: Counter}); each Counter's .team is the club he's with (a traded player's rows add
    up)."""
    rows = [r for rs in save["history"].values() for r in rs]
    if not rows:
        return None
    year = max(r["year"] for r in rows)
    season = min((g["day"] for g in save["games"]), default=None)
    last = season is not None and day(season).year != year
    # the season's over in the postseason (the schedule then holds only the playoff games, and the standings are the
    # playoffs' records), or when the standings are back at 0-0 with this year's lines kept
    final = not last and (in_postseason(save) or not any(sum(v) for v in save["records"].values()))
    games = {db.franchises[i]: (162 if last else sum(v)) for i, v in save["records"].items()}
    bat, pit = {}, {}
    for k, rs in save["history"].items():
        for r in rs:
            if r["year"] != year or r["team"] >= len(db.franchises):
                continue
            d = bat if r["batter"] else pit
            st = d.setdefault(k, collections.Counter())
            st.update(r["stats"])
            st.team = db.franchises[r["team"]]
    if final:  # a club's games then: the most any of its hitters played (equal to the record in every save checked;
        # a dynasty's season can be shorter than 162)
        for x in bat.values():
            games[x.team] = max(games.get(x.team, 0), x["g"])
    return dict(year=year, last_season=last, final=final, games=games, bat=bat, pit=pit)



# ---- the game's award and All-Star scores (default.xbe 0x483600 and 0x45D810: FORMAT_NOTES "The game's league
# news"), as the MVP Inbox's race updates, the in-game League News and the awards themselves have them --------------
AS_SLOTS = (("C", 2), ("1B", 2), ("2B", 2), ("3B", 2), ("SS", 2), ("OF", 6), ("SP", 5), ("RP", 4))
AS_POS = {1: "C", 2: "1B", 3: "2B", 4: "3B", 5: "SS", 6: "OF", 7: "OF", 8: "OF", 0: "SP", 10: "RP"}


def award_full_season(root):
    """the Dynasty Adjustments' award_full_season (short seasons: the awards count numbers as if over 162 games), on
    unless the settings say false"""
    try:
        with open(os.path.join(root, "mvp05-settings.toml"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r"\s*award_full_season\s*=\s*(\w+)", line)
                if m:
                    return m.group(1).lower() != "false"
    except (OSError, TypeError):
        pass
    return True


def club_records_for_awards(save, db, stats=None):
    """{club: (W, L)} of the regular season: the standings, or in the postseason the regular season's last ones (its
    backup), or else the clubs' pitchers' wins and losses this season (stats)"""
    if not in_postseason(save):
        return {db.franchises[i]: tuple(v) for i, v in save["records"].items() if i < len(db.franchises)}
    reg = (save.get("regular") or {}).get("records")
    if reg:
        return {db.franchises[i]: tuple(v) for i, v in reg.items() if i < len(db.franchises)}
    tot = collections.defaultdict(lambda: [0, 0])
    for x in (stats or {}).get("pit", {}).values():
        tot[x.team][0] += x["w"]
        tot[x.team][1] += x["l"]
    return {t: tuple(v) for t, v in tot.items()}


def game_scores(save, db, stats, season_len, full_season=True):
    """Each big-leaguer's scores by the game's formulas: {key: dict(team, league, side "bat"/"pit", role (C ... RP),
    hit (R + RBI + SB + 100 OPS + 10 star + club wins), pit (50 K/IP + IP/3 + 100 W% + 3 SV + 10 W - 50 ERA + 10 star +
    club wins), rel (3 SV + 2 W - 2 L - 2 blown saves), qualify dict(award, all_star, rookie_side ...))}. full_season:
    a short season's counting numbers as if over 162 games (award_full_season), the minimums as they are."""
    if not stats:
        return {}
    rec = club_records_for_awards(save, db, stats)
    S = 162 / season_len if full_season and 12 <= season_len < 162 else 1.0
    stars, codes = save.get("stars") or {}, save.get("pos_codes") or {}
    hurt = {h["player"] for h in save.get("hurt") or [] if h.get("days")}
    blown = {k: v[1] for k, v in (save.get("pitch_now") or {}).items()}
    league = lambda t: int(db.teams.get(t, {}).get(4, -1))
    out = {}
    for side in ("bat", "pit"):
        for k, x in stats[side].items():
            t = x.team
            w, l_ = rec.get(t, (0, 0))
            G = w + l_
            star = stars.get(k, 0)
            code = codes.get(k)
            if side == "bat":
                if code in (0, 10, None) and code is not None:
                    continue  # (a pitcher's at-bats)
                pa = x["ab"] + x["bb"] + x["sf"]
                if not pa:
                    continue
                score = S * (x["r"] + x["rbi"] + x["sb"] + w) + 100 * (obp(x) + slg(x)) + 10 * star
                out[k] = dict(team=t, league=league(t), side=side, role=AS_POS.get(code, "DH"), hit=score,
                              award=pa >= 3.1 * G, rookie_ok=pa >= 2 * G, all_star=pa >= 1.5 * G, hurt=k in hurt)
            else:
                ip = x["outs"] // 3  # (the game's whole innings)
                if not ip:
                    continue
                era = 27 * x["er"] / x["outs"]
                wp = x["w"] / (x["w"] + x["l"]) if x["w"] + x["l"] else 0
                rp = code == 10
                score = 50 * x["so"] / ip + S * (ip / 3 + 3 * x["sv"] + 10 * x["w"] + w) + 100 * wp - 50 * era + 10 * star
                rel = S * (3 * x["sv"] + 2 * x["w"] - 2 * x["l"] - 2 * blown.get(k, 0))
                need = G / 3 if rp else G
                out[k] = dict(team=t, league=league(t), side=side, role="RP" if rp else "SP", pit=score, rel=rel,
                              award=ip >= need, rookie_ok=ip >= G / 2, all_star=ip >= need, hurt=k in hurt,
                              sv=x["sv"])
    return out


def _award_why(x, side):
    if side == "bat":
        return (f"{rate3(x['h'] / x['ab'])}/{rate3(obp(x))}/{rate3(slg(x))}, {x['hr']} HR, {x['rbi']} RBI"
                if x["ab"] else "")
    era = 27 * x["er"] / x["outs"] if x["outs"] else 0
    ip = f"{x['outs'] // 3}.{x['outs'] % 3}"
    if x["sv"] >= 5 and x["outs"] < 120:
        return f"{x['sv']} SV, {era:.2f} ERA, {ip} IP, {x['so']} K"
    return f"{x['w']}-{x['l']}, {era:.2f} ERA, {ip} IP, {x['so']} K"


def game_awards(save, db, stats, scores, ref, most=10):
    """The award races as the game decides them: {0 AL / 1 NL: {"MVP"|"Cy Young"|"Rookie": [(key, team, why)]}}, best
    first. MVP: every qualified player (hitters by the hitters' score, pitchers by the pitchers'); Cy Young: qualified
    pitchers; Rookie: under 30, at most 30 big-league games before this season (15 for a pitcher), 2 plate appearances
    or half an inning a club game."""
    if not scores:
        return {}
    year = stats["year"]
    prior = collections.Counter()
    for k, rs in save["history"].items():
        for r in rs:
            if r["year"] < year and r["team"] < len(db.franchises):
                prior[(k, "bat" if r["batter"] else "pit")] += r["stats"].get("g", 0)
    out = {}
    for lg_ in (0, 1):
        mvp, cy, roy = [], [], []
        for k, v in scores.items():
            if v["league"] != lg_:
                continue
            x = stats[v["side"]][k]
            sc = v["hit"] if v["side"] == "bat" else v["pit"]
            row = (sc, k, v["team"], _award_why(x, v["side"]))
            if v["award"]:
                mvp.append(row)
                if v["side"] == "pit":
                    cy.append(row)
            age = db.age(k, ref)
            if v["rookie_ok"] and (age is None or age < 30) and \
                    prior[(k, v["side"])] <= (30 if v["side"] == "bat" else 15):
                roy.append(row)
        out[lg_] = {name: [(k, t, why) for _, k, t, why in sorted(lst, key=lambda z: -z[0])[:most]]
                    for name, lst in (("MVP", mvp), ("Cy Young", cy), ("Rookie", roy))}
    return out


def all_star_votes(scores):
    """The All-Star vote by position, as the game picks its teams (FORMAT_NOTES: two each at C, 1B, 2B, 3B and SS, six
    outfielders, five starters, four relievers: the saves leaders, one a club, then by the Rolaids score; injured
    players out): {0 AL / 1 NL: {position: [(key, team, votes)]}} with the players in line first (the slots), then
    the next ones. Votes: the game's All-Star score x 10,000, to the thousand (the game shows no count)."""
    out = {}
    votes = lambda s: max(0, int(round(s * 10_000, -3)))
    for lg_ in (0, 1):
        pool = {k: v for k, v in scores.items() if v["league"] == lg_ and v["all_star"] and not v["hurt"]}
        by = {}
        for pos, n in AS_SLOTS:
            if pos == "RP":
                rps = [(k, v) for k, v in pool.items() if v["side"] == "pit" and v["role"] == "RP"]
                top, clubs = [], set()
                for k, v in sorted(rps, key=lambda kv: (-kv[1]["sv"], -kv[1]["rel"])):
                    if v["sv"] and v["team"] not in clubs and len(top) < n:
                        top.append(k)
                        clubs.add(v["team"])
                rest = sorted((k for k, v in rps if k not in top), key=lambda k: -pool[k]["rel"])
                order = top + rest
                key = lambda k: pool[k]["rel"]
            else:
                side, sc = ("pit", "pit") if pos == "SP" else ("bat", "hit")
                order = sorted((k for k, v in pool.items() if v["side"] == side and v["role"] == pos),
                               key=lambda k: -pool[k][sc])
                key = lambda k, sc=sc: pool[k][sc]
            by[pos] = [(k, pool[k]["team"], votes(key(k))) for k in order[:n + 3]]
        out[lg_] = by
    return out


def all_star_window(save, all_star_games):
    """(first day, game day) of the All-Star vote as day numbers: from 45% of the way from Opening Day to the All-Star
    Game (May 18 in a 162-game season, about the game's first Sunday on or after May 15; in a short season the
    game's date never comes before its All-Star Game) to the game; None without the game, or once it's played"""
    if not all_star_games or all_star_games[0]["played"]:
        return None
    ag = all_star_games[0]["day"]
    first = min((g["day"] for g in save["games"] if g["home"] != g["away"] and g["day"] < ag), default=None)
    if first is None:
        return None
    return first + round(0.45 * (ag - first)), ag

def farm_report(save, db, stats, ref, most=5):
    """The farm teams' season (the player history's rows of this year at the AAA, AA and A clubs): dict(levels
    {"AAA"|"AA"|"A": {category: [(key, team, text)]}}, teams {farm team: dict(bat, pit, games)}, prospects [(key,
    team, age, text)]). Qualifying as in the big leagues, by the farm club's games (the most any hitter played)."""
    if not stats:
        return {}
    year = stats["year"]
    teams = collections.defaultdict(lambda: dict(bat={}, pit={}, games=0))
    for k, rs in save["history"].items():
        for r in rs:
            if r["year"] != year or r["team"] < len(db.franchises):
                continue
            t = db.team_at(r["team"])
            if t not in db.levels:
                continue
            d = teams[t]["bat" if r["batter"] else "pit"]
            st = d.setdefault(k, collections.Counter())
            st.update(r["stats"])
            st.team = t
    for t, v in teams.items():
        v["games"] = max((x["g"] for x in v["bat"].values()), default=0)
    if not teams:
        return {}
    levels = {}
    for lv in ("AAA", "AA", "A"):
        mine = [t for t in teams if db.levels[t] == lv]
        b = [(k, x) for t in mine for k, x in teams[t]["bat"].items()]
        p = [(k, x) for t in mine for k, x in teams[t]["pit"].items()]
        g = lambda x: teams[x.team]["games"]
        qb = [(k, x) for k, x in b if x["ab"] and x["ab"] >= 2.7 * g(x)]
        qp = [(k, x) for k, x in p if x["outs"] and x["outs"] >= g(x)]
        cat = {}
        cat["AVG"] = [(k, x.team, rate3(x["h"] / x["ab"])) for k, x in
                      sorted(qb, key=lambda z: (-z[1]["h"] / z[1]["ab"], -z[1]["ab"]))][:most]
        cat["HR"] = [(k, x.team, str(x["hr"])) for k, x in sorted(b, key=lambda z: -z[1]["hr"]) if x["hr"]][:most]
        cat["RBI"] = [(k, x.team, str(x["rbi"])) for k, x in sorted(b, key=lambda z: -z[1]["rbi"]) if x["rbi"]][:most]
        cat["SB"] = [(k, x.team, str(x["sb"])) for k, x in sorted(b, key=lambda z: -z[1]["sb"]) if x["sb"]][:most]
        cat["OPS"] = [(k, x.team, rate3(obp(x) + slg(x))) for k, x in
                      sorted(qb, key=lambda z: -(obp(z[1]) + slg(z[1])))][:most]
        cat["W"] = [(k, x.team, str(x["w"])) for k, x in sorted(p, key=lambda z: (-z[1]["w"], z[1]["l"])) if x["w"]][:most]
        cat["ERA"] = [(k, x.team, f"{27 * x['er'] / x['outs']:.2f}") for k, x in
                      sorted(qp, key=lambda z: (z[1]["er"] / z[1]["outs"], -z[1]["outs"]))][:most]
        cat["SO"] = [(k, x.team, str(x["so"])) for k, x in sorted(p, key=lambda z: -z[1]["so"]) if x["so"]][:most]
        cat["SV"] = [(k, x.team, str(x["sv"])) for k, x in sorted(p, key=lambda z: -z[1]["sv"]) if x["sv"]][:most]
        levels[lv] = cat
    # the prospects: the database's top-prospect flag (column 43), or a player the dynasty made (not in it), or 23
    # and under; ranked by his line against his level's (OPS for a hitter, ERA for a pitcher), the levels weighted
    lvw = {"AAA": 1.0, "AA": 0.9, "A": 0.78}
    pool = []
    for t, v in teams.items():
        for side in ("bat", "pit"):
            for k, x in v[side].items():
                p = db.players.get(k)
                age = db.age(k, ref)
                if not ((p and p.get(43) == "1") or p is None or (age is not None and age <= 23)):
                    continue
                if side == "bat":
                    if x["ab"] < max(25, 1.2 * v["games"]):
                        continue
                    o = obp(x) + slg(x)
                    score = (o - 0.70) * 100 + x["hr"] * 0.3 + x["sb"] * 0.1
                    text = (f"{rate3(x['h'] / x['ab'])}, {x['hr']} HR, {x['rbi']} RBI"
                            + (f", {x['sb']} SB" if x["sb"] >= 5 else "") + f", {rate3(o)} OPS")
                else:
                    if x["outs"] < max(30, 1.5 * v["games"]):
                        continue
                    era = 27 * x["er"] / x["outs"]
                    score = (4.5 - era) * 5 + x["so"] * 27 / x["outs"] * 1.2 + x["w"] * 0.4 + x["sv"] * 0.1
                    score *= min(1, x["outs"] / (3.6 * max(v["games"], 1))) ** 0.5  # (a starter's workload counts)
                    text = (f"{x['w']}-{x['l']}" + (f", {x['sv']} SV" if x["sv"] else "")
                            + f", {era:.2f} ERA, {x['so']} K in {x['outs'] // 3}" + (f".{x['outs'] % 3}" if x["outs"] % 3 else "") + " IP")
                bonus = 4 if (p and p.get(43) == "1") else 0
                young = (24 - age) * 1.5 if age is not None else 1.5
                pool.append(((score + bonus + young) * lvw[db.levels[t]], k, t, age, text))
    seen, prospects = set(), []
    for _, k, t, age, text in sorted(pool, key=lambda z: -z[0]):
        if k not in seen:
            seen.add(k)
            prospects.append((k, t, age, text))
    return dict(levels=levels, teams=dict(teams), prospects=prospects[:30])


def power_rankings(save, db, through=None):
    """The 30 clubs ranked on the results up to day `through` (all of them when None): a blend of the record, the
    run differential (its Pythagorean record) and the last 10 games. [(team, score, dict(w, l, rs, ra, last10,
    streak))], best first; [] before a week of games or in the postseason."""
    played = sorted((g for g in save["games"] if g["played"] and (through is None or g["day"] <= through)),
                    key=lambda g: g["day"])
    teams = [t for t in db.franchises if t in db.teams]
    if len(played) < 45 or not all(g["home"] in teams and g["away"] in teams for g in played[:5]):
        return []
    rec = {t: dict(w=0, l=0, rs=0, ra=0, form=[]) for t in teams}
    for g in played:
        for me, them, mr, tr in ((g["home"], g["away"], g["hr"], g["ar"]), (g["away"], g["home"], g["ar"], g["hr"])):
            if me not in rec:
                continue
            r = rec[me]
            r["w" if mr > tr else "l"] += 1
            r["rs"] += mr
            r["ra"] += tr
            r["form"].append("W" if mr > tr else "L")
    out = []
    for t, r in rec.items():
        n = r["w"] + r["l"]
        if not n:
            continue
        pct = r["w"] / n
        pyth = r["rs"] ** 1.83 / max(1, r["rs"] ** 1.83 + r["ra"] ** 1.83)
        last = r["form"][-10:]
        l10 = last.count("W") / len(last)
        weight = min(1, n / 60)  # (early on the run differential says more than the record)
        score = (0.45 * weight + 0.25) * pct + (0.6 - 0.45 * weight + 0.15) * pyth + 0.15 * l10
        k = 0
        while k < len(r["form"]) and r["form"][-1 - k] == r["form"][-1]:
            k += 1
        out.append((t, score, dict(w=r["w"], l=r["l"], rs=r["rs"], ra=r["ra"], last10=f"{last.count('W')}-{last.count('L')}",
                                   streak=f"{r['form'][-1]}{k}" if r["form"] else "")))
    return sorted(out, key=lambda z: -z[1])


def power(save, db, stats):
    """This edition's power rankings, with each club's rank a week of games before (from the same results), and a
    line about it: [dict(team, rank, was, score, w, l, rs, ra, last10, streak, note)]"""
    now = power_rankings(save, db)
    if not now:
        return []
    last = max(g["day"] for g in save["games"] if g["played"])
    then = {t: i + 1 for i, (t, _, _) in enumerate(power_rankings(save, db, last - 7))}
    bat = (stats or {}).get("bat", {})
    pit = (stats or {}).get("pit", {})
    best = {}
    for k, x in bat.items():
        if x["hr"] > best.get((x.team, "hr"), (0, None))[0]:
            best[(x.team, "hr")] = (x["hr"], k)
    for k, x in pit.items():
        if x["w"] > best.get((x.team, "w"), (0, None))[0]:
            best[(x.team, "w")] = (x["w"], k)
    out = []
    for i, (t, score, r) in enumerate(now):
        rank, was = i + 1, then.get(t)
        diff = r["rs"] - r["ra"]
        bits = []
        if r["streak"] and int(r["streak"][1:]) >= 4:
            bits.append(f"{'won' if r['streak'][0] == 'W' else 'lost'} {r['streak'][1:]} straight")
        elif r["last10"] in ("8-2", "9-1", "10-0"):
            bits.append(f"{r['last10']} in the last 10")
        elif r["last10"] in ("2-8", "1-9", "0-10"):
            bits.append(f"{r['last10']} in the last 10")
        if abs(diff) >= 25:
            bits.append(f"a {'+' if diff > 0 else '&minus;'}{abs(diff)} run differential")
        hr, w = best.get((t, "hr")), best.get((t, "w"))
        if hr and hr[0] >= 3:
            bits.append(f"{{P{hr[1]:x}}}'s {hr[0]} home runs")
        elif w and w[0] >= 3:
            bits.append(f"{{P{w[1]:x}}}'s {w[0]} wins")
        if was and was - rank >= 4:
            lead = f"Up {was - rank} spots"
        elif was and rank - was >= 4:
            lead = f"Down {rank - was} spots"
        else:
            lead = ""
        note = (lead + (": " if lead and bits else "")) + ", ".join(bits)
        out.append(dict(team=t, rank=rank, was=was, score=score, note=note[:1].upper() + note[1:] + ("." if note else ""),
                        **r))
    return out


ROUNDS = ("Division Series", "Championship Series", "World Series")


def playoffs(save, db):
    """The postseason's series from its schedule: [dict(round 0-2, name ("ALDS", "NLCS", "World Series"), league 0/1
    (None for the World Series), top (the team at home in game 1: the higher seed), other, best (5 or 7), wins {team:
    n}, games [game ...], winner or None, leader or None)], the rounds in order, the American League's first. The
    series a round didn't need are already gone from the schedule; a later round is there once the one before ends."""
    if not in_postseason(save):
        return []
    by = collections.OrderedDict()
    for g in sorted(save["games"], key=lambda g: g["day"]):
        if g["home"] in db.teams and g["away"] in db.teams:
            by.setdefault(frozenset((g["home"], g["away"])), []).append(g)
    starts = sorted({gs[0]["day"] for gs in by.values()})
    out = []
    # a round's series start within a day or two of each other; the next round starts after the last one's games
    rnd, first = -1, None
    for gs in sorted(by.values(), key=lambda gs: gs[0]["day"]):
        if first is None or gs[0]["day"] - first > 2:
            rnd, first = rnd + 1, gs[0]["day"]
        top, other = gs[0]["home"], gs[0]["away"]
        lgs = {int(db.teams[t].get(4, 0)) for t in (top, other)}
        league = lgs.pop() if len(lgs) == 1 else None
        r = min(rnd, 2) if league is not None else 2
        best = 5 if r == 0 else 7
        wins = {top: 0, other: 0}
        for g in gs:
            if g["played"]:
                wins[g["home"] if g["hr"] > g["ar"] else g["away"]] += 1
        need = best // 2 + 1
        winner = next((t for t, n in wins.items() if n >= need), None)
        leader = None if wins[top] == wins[other] else max(wins, key=wins.get)
        name = ("World Series" if r == 2 else ("AL" if league == 0 else "NL") + ("DS" if r == 0 else "CS"))
        out.append(dict(round=r, name=name, league=league, top=top, other=other, best=best, wins=wins, games=gs,
                        winner=winner, leader=leader))
    out.sort(key=lambda x: (x["round"], x["league"] if x["league"] is not None else 2, x["games"][0]["day"]))
    return out


def series_previews(rs, stats, db, regular):
    """A preview for each postseason series, in rs's order: dict(teams {team: dict(record (W, L) or None, how ("AL
    Central champions", "AL wild card" or ""), avg, obp, slg, hr, era, hitters [(key, line)], rotation [(key, line)],
    closer (key, line) or None)}, season (wins by each in the regular season's meetings) or None, through (a date: the
    regular season backup's last day when it ends before the season does) or None). The team lines are this season's
    (the player history: every player's line, with his club now); the records, the meetings and how a club got in
    are from regular, the newest backup from the regular season (with_backups), when there is one."""
    if not rs:
        return []
    stats = stats or {"bat": {}, "pit": {}, "games": {}}
    reg_rec, how, through, meet = {}, {}, None, collections.Counter()
    if regular:
        clubs = set(db.franchises)
        reg_rec = {db.franchises[i]: v for i, v in regular["records"].items() if i < len(db.franchises)}
        rest = [g for g in regular["games"] if g["home"] in clubs and g["away"] in clubs]
        if any(not g["played"] for g in rest):
            through = day(max(g["day"] for g in rest if g["played"]))
        for g in rest:
            if g["played"]:
                meet[(g["home"] if g["hr"] > g["ar"] else g["away"], frozenset((g["home"], g["away"])))] += 1
        for t, ev in race_days(regular, db).items():
            lgn = ("AL", "NL")[int(db.teams[t].get(5, 0)) // 3]
            if "div" in ev:
                how[t] = f"{DIVISIONS[int(db.teams[t].get(5, 0))]} champions"
            elif "wc" in ev:
                how[t] = f"{lgn} wild card"
    out = []
    for sr in rs:
        teams = {}
        for t in (sr["top"], sr["other"]):
            bat = [(k, x) for k, x in stats["bat"].items() if x.team == t]
            pit = [(k, x) for k, x in stats["pit"].items() if x.team == t]
            ab = sum(x["ab"] for _, x in bat)
            h = sum(x["h"] for _, x in bat)
            bb = sum(x["bb"] for _, x in bat)
            sf = sum(x.get("sf", 0) for _, x in bat)
            tb = sum(x["tb"] for _, x in bat)
            outs = sum(x["outs"] for _, x in pit)
            er = sum(x["er"] for _, x in pit)
            g_ = stats["games"].get(t, 0) or 1
            hitters = sorted((kx for kx in bat if kx[1]["ab"] >= 2.7 * g_), key=lambda kx: -(obp(kx[1]) + slg(kx[1])))
            starters = sorted((kx for kx in pit if kx[1]["g"] and kx[1]["outs"] / kx[1]["g"] >= 12),
                              key=lambda kx: -kx[1]["outs"])
            closer = max(pit, key=lambda kx: kx[1]["sv"], default=None)
            era = lambda x: f"{27 * x['er'] / x['outs']:.2f}" if x["outs"] else "-"
            teams[t] = dict(
                record=reg_rec.get(t), how=how.get(t, ""),
                avg=h / ab if ab else 0, obp=(h + bb) / max(1, ab + bb + sf), slg=tb / ab if ab else 0,
                hr=sum(x["hr"] for _, x in bat), era=27 * er / outs if outs else 0,
                hitters=[(k, f"{rate3(x['h'] / x['ab'])}/{rate3(obp(x))}/{rate3(slg(x))}, {x['hr']} HR, {x['rbi']} RBI")
                         for k, x in hitters[:3]],
                rotation=[(k, f"{x['w']}-{x['l']}, {era(x)} ERA, {x['so']} K") for k, x in starters[:4]],
                closer=(closer[0], f"{closer[1]['sv']} saves, {era(closer[1])} ERA")
                if closer and closer[1]["sv"] else None)
        pair = frozenset((sr["top"], sr["other"]))
        season = {t: meet[(t, pair)] for t in pair} if regular else None
        out.append(dict(teams=teams, season=season, through=through))
    return out


def series_line(s, club):
    """ "Royals lead 2-1", "Tigers win 3-0", "Tied 1-1", "Game 1 Wednesday" (club: a team's name)"""
    a, b = s["top"], s["other"]
    wa, wb = s["wins"][a], s["wins"][b]
    if s["winner"]:
        w = s["winner"]
        l_ = b if w == a else a
        return f"{club(w)} win {s['wins'][w]}-{s['wins'][l_]}"
    if not wa and not wb:
        return "Game 1 " + day(s["games"][0]["day"]).strftime("%A")
    if wa == wb:
        return f"Tied {wa}-{wb}"
    w = s["leader"]
    return f"{club(w)} lead {s['wins'][w]}-{min(wa, wb)}"


def season_leaders(save, db, most=10, stats=None):
    """This season's leaders in each league: {0 (AL) / 1 (NL): {"AVG"|"HR"|"RBI"|"W"|"ERA"|"SV"|"SO": [(key, team,
    text)]}, year, last_season}. AVG needs 2.7 at-bats a team game, ERA an inning every three team games (the game's
    own list, checked)."""
    st = stats or season_stats(save, db)
    if not st:
        return {}
    year, games, bat, pit = st["year"], st["games"], st["bat"], st["pit"]
    out = {}
    for lg in (0, 1):
        def mine(d):
            return [(k, s) for k, s in d.items() if int(db.teams.get(s.team, {}).get(4, -1)) == lg]
        b, p = mine(bat), mine(pit)
        cat = {}
        cat["HR"] = [(k, s.team, str(s["hr"])) for k, s in sorted(b, key=lambda z: -z[1]["hr"]) if s["hr"]][:most]
        q = [(k, s) for k, s in b if s["ab"] and s["ab"] >= 2.7 * games.get(s.team, 0)]
        cat["AVG"] = [(k, s.team, f"{s['h'] / s['ab']:.3f}".lstrip("0"))
                      for k, s in sorted(q, key=lambda z: (-z[1]["h"] / z[1]["ab"], -z[1]["ab"]))][:most]
        cat["W"] = [(k, s.team, str(s["w"])) for k, s in sorted(p, key=lambda z: (-z[1]["w"], z[1]["l"])) if s["w"]][:most]
        q = [(k, s) for k, s in p if s["outs"] and s["outs"] >= games.get(s.team, 0)]
        cat["ERA"] = [(k, s.team, f"{27 * s['er'] / s['outs']:.2f}")
                      for k, s in sorted(q, key=lambda z: (z[1]["er"] / z[1]["outs"], -z[1]["outs"]))][:most]
        cat["SV"] = [(k, s.team, str(s["sv"])) for k, s in sorted(p, key=lambda z: -z[1]["sv"]) if s["sv"]][:most]
        cat["RBI"] = [(k, s.team, str(s["rbi"])) for k, s in sorted(b, key=lambda z: -z[1]["rbi"]) if s["rbi"]][:most]
        q = [(k, s) for k, s in b if s["ab"] and s["ab"] >= 2.7 * games.get(s.team, 0)]
        cat["OPS"] = [(k, s.team, rate3(obp(s) + slg(s))) for k, s in sorted(q, key=lambda z: -(obp(z[1]) + slg(z[1])))][:most]
        cat["SO"] = [(k, s.team, str(s["so"])) for k, s in sorted(p, key=lambda z: -z[1]["so"]) if s["so"]][:most]
        out[lg] = cat
    out["year"] = year
    out["last_season"] = st["last_season"]
    out["final"] = st["final"]
    return out


def _lib():
    import sys
    lib = os.path.join(HERE, "mvp05", "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)


def _players(x):
    """{player key: name} and [(key, injury kind, days left)] from the save's player records (tagged table 8,
    3250 records of 60 bytes: first name at 8, last at 20; field 0x1E the injury's kind, 0x1F its days left, the
    fields the in-game injury hook reads), found through the player key list (key, record, record)."""
    import dynasty05 as DY
    with DY._in_lib():  # (the converter's tables load from its own folder)
        import packe_decomp_layout as L
        import tablesconv as T
    tg = T.tags(x, T.TX)
    t8 = x[tg[8] + 4:tg[9]]
    if len(t8) != 3250 * 60:
        raise NewsError("this save's player records aren't where they should be")
    for start in range(tg[6], tg[6] + 1024, 4):
        if struct.unpack_from("<II", x, start) == (3250, 3250):
            break
    else:
        raise NewsError("this save's player list isn't where it should be")
    names, hurt, contracts, positions, born, codes, second, prospect, speed = {}, [], {}, {}, {}, {}, {}, {}, {}
    star = {}
    fielding = {}
    status = {}
    mood_fields = {}
    for i in range(3250):
        key, row, _ = struct.unpack_from("<III", x, start + 8 + 12 * i)
        if row >= 3250:
            continue
        # a record's 60 bytes are 60 * row on: its words 0-5 first (24 bytes), then words 6-7 and the names, which is
        # the layout's record turned by 24 (checked: contracts and injuries against the game's screens and the
        # disabled lists; the converters' frame, 24 bytes on, puts words 0-5 with the record before)
        o = 60 * row
        r = t8[o + 24:o + 60] + t8[o:o + 24]
        first = r[8:20].split(b"\0")[0].decode("latin-1").strip()
        last = r[20:36].split(b"\0")[0].decode("latin-1").strip()
        if first or last:
            names[key] = " ".join(f"{first} {last}".split())
        f = L.xb_fields(r)
        prospect[key] = f.get("f17", 0)  # (the top-prospect flag, the database's column 43)
        status[key] = f.get("f32", 0)  # (the role he expects, the Current Contract screen's status: role_check())
        mood_fields[key] = (f.get("f1B", 0) & 3, f.get("f34", 0), f.get("f35", 0), f.get("f36", 0))  # (personality,
        # how he felt about his deal: player_mood())
        # (star power, 0-4: bits 404-406 of the turned record, the toolkit's 116; the save's own, which a dynasty's
        # new players have where their reused key's database row has a retired player's)
        star[key] = (int.from_bytes(r, "little") >> 404) & 7
        speed[key] = f.get("f0D", 0)  # (speed, 0-100 as the Edit Player screen has it; the database's column 23)
        # the Edit Player screen's Fielding / Running page, each 0-15 in the record: fielding f10, range f11, throwing
        # strength f0E, throwing accuracy f0F, durability f12, stealing aggressiveness f14, baserunning f15 (checked:
        # 25 Royals in the 2009 Opening Day save, every value). Shown as 0-50 by tens, then 55-100 by fives
        fielding[key] = tuple(_rating_15(f.get(n_, 0)) for n_ in ("f10", "f11", "f0E", "f0F", "f12", "f14", "f15"))
        if f.get("f1F"):
            hurt.append(dict(player=key, kind=f.get("f1E", 0), days=f["f1F"]))
        if f.get("f19"):  # his contract: years left (this season counts) and the salary, in $100,000 steps from
            # $100,000 (f18 37 is the $3.80M a year the game shows)
            contracts[key] = ((f["f18"] + 1) * 100_000, f["f19"])
        # his position, bits 341-344 of the record (0 or 10 a pitcher, 1 C, 2 1B ... 6-8 the outfield), and bit 354
        # his throwing hand (1 left): for the players the dynasty made, whom the game's database doesn't have
        # (checked against the database's own: 87% the same position, 96% the same hand for pitchers)
        bits = int.from_bytes(r, "little")
        code, left = (bits >> 341) & 15, (bits >> 354) & 1
        if (bits >> 304) & 0x7FFF:  # and his birth date, bits 304-318: days from 1948-01-01 (the database's column 45)
            born[key] = (bits >> 304) & 0x7FFF
        codes[key] = code  # (the position the game lists him at now: a move made in the game shows here)
        # bits 345-348: his secondary position, the player info's second slot (the database's column 6): 1 C ... 9
        # DH, 11 any outfield spot, 12 any infield spot, 13 utility (the game's "Util", undefined: catchers have it too); the same as his position
        # for none. A pitcher's is the other role (a starter's 10, a reliever's 0): every pitcher has it
        second[key] = (bits >> 345) & 15
        positions[key] = ("LHP" if left else "RHP") if code in (0, 10) else \
            {1: "C", 2: "1B", 3: "2B", 4: "3B", 5: "SS", 6: "LF", 7: "CF", 8: "RF", 9: "DH"}.get(code, "")
    return names, hurt, contracts, (positions, born, codes, second, prospect, speed, fielding, star, status,
                                    mood_fields)


def _rating_15(v):
    """a 0-15 rating as the game shows it: 0, 10 ... 50, then 55, 60 ... 95, and 99 at the top"""
    return 10 * v if v <= 5 else 99 if v == 15 else 50 + 5 * (v - 5)


def _careers(x):
    """Every player's big-league career (the player history keeps only his last 16 seasons; these are whole, the
    real seasons and the dynasty's): {"bat": {key: Counter(g, ab, h, hr, rbi, r, sb)}, "pit": {key: Counter(g, er,
    l, w, sv, bb, so, outs)}}. Hitters: region 16's 16-byte table, a row a player (FORMAT_NOTES 3.6); pitchers:
    table 24, by the stats key list. Checked: Sheffield 488 HR, Sosa 588; Maddux 313 W, Clemens 4,465 SO."""
    import dynasty05 as DY
    with DY._in_lib():
        import tablesconv as T
    out = {"bat": {}, "pit": {}}
    try:
        tg = T.tags(x, T.TX)
        start = next(a for a in range(tg[6], tg[6] + 1024, 4) if struct.unpack_from("<II", x, a) == (3250, 3250))
        rows = {}
        for i in range(3250):
            k, r = struct.unpack_from("<II", x, start + 8 + 12 * i)
            rows[k] = r
        v = tg[16] + 39004 + 5 * 13004 + 4  # region 16: the 12-byte table, five 4-byte ones, then this
        for k, r in rows.items():
            if r >= 3250:
                continue
            w = struct.unpack_from("<4I", x, v + 16 * r)
            a, b, c, d = _bits(w[0], (12, 14)), _bits(w[1], (13, 10)), _bits(w[2], (12, 12)), _bits(w[3], (11,))
            if a[1]:
                out["bat"][k] = collections.Counter(g=a[0], ab=a[1], h=b[0], hr=b[1], rbi=c[0], r=c[1], sb=d[0])
        q = tg[16] + 156028  # the stats key list, after it
        n = struct.unpack_from("<I", x, q)[0]
        if n <= 1800:
            for i in range(n):
                k, r = struct.unpack_from("<II", x, q + 8 + 12 * i)
                if r >= 1800:
                    continue
                w = struct.unpack_from("<3I", x, tg[24] + 4 + 12 * r)
                a, b, c = _bits(w[0], (11, 12, 9)), _bits(w[1], (10, 10, 12)), _bits(w[2], (13, 13, 2))
                if c[1] or c[2]:
                    out["pit"][k] = collections.Counter(g=a[0], er=a[1], l=a[2], w=b[0], sv=b[1], bb=b[2], so=c[0],
                                                        outs=3 * c[1] + c[2])
    except (StopIteration, struct.error, IndexError, ValueError):
        pass
    return out


# milestones: the marks, and how close counts as "within reach" (FORMAT: stat, label, marks, reach)
MILESTONES = (("bat", "hr", "home runs", (100, 150, 200, 250, 300, 350, 400, 450, 500, 550, 600, 650, 700, 750, 800), 10),
              ("bat", "h", "hits", (1000, 1500, 2000, 2500, 3000, 3500, 4000), 60),
              ("bat", "rbi", "RBIs", (1000, 1500, 2000), 40),
              ("bat", "sb", "stolen bases", (200, 300, 400, 500, 600), 15),
              ("pit", "w", "wins", (100, 150, 200, 250, 300, 350), 8),
              ("pit", "sv", "saves", (100, 200, 300, 400, 500, 600), 15),
              ("pit", "so", "strikeouts", (1000, 1500, 2000, 2500, 3000, 3500, 4000, 4500, 5000), 80))


def milestones(save, db, stats):
    """(near, reached): near [(key, team, stat label, mark, to go)] the active players within reach of a career mark,
    closest first; reached [(key, team, label, mark)] the marks passed this season (the career less this season's
    line was short of it)."""
    car = save.get("careers") or {}
    if not car or not stats:
        return [], []
    on = {k: db.franchises[i] for i, ks in save["rosters"].items() if i < len(db.franchises) for k in ks}
    near, reached = [], []
    for side, stat, label, marks, reach in MILESTONES:
        season = stats["bat" if side == "bat" else "pit"]
        for k, c in car[side].items():
            team = on.get(k) or getattr(season.get(k), "team", None)
            if team not in db.franchises:
                continue
            have = c[stat]
            nxt = next((m for m in marks if m > have), None)
            if nxt is not None and nxt - have <= reach:
                near.append((k, team, label, nxt, nxt - have))
            if not stats["last_season"]:
                before = have - (season[k][stat] if k in season else 0)
                for m in marks:
                    if before < m <= have:
                        reached.append((k, team, label, m))
    # how famous a mark is: 500 HR, 3,000 hits, 2,000 RBIs, 500 SB, 300 wins, 400 saves and 3,000 strikeouts are 1
    fame = {"home runs": 500, "hits": 3000, "RBIs": 2000, "stolen bases": 500, "wins": 300, "saves": 400,
            "strikeouts": 3000}
    reach = {x_[2]: x_[4] for x_ in MILESTONES}
    near.sort(key=lambda z: z[4] / reach[z[2]] - z[3] / fame[z[2]])
    reached.sort(key=lambda z: -z[3] / fame[z[2]])
    return near, reached


def list_name(label):
    """ "home run", "RBI", "hits": a stat as its all-time list is called"""
    return {"home runs": "home run", "RBIs": "RBI", "stolen bases": "stolen base", "strikeouts": "strikeout"}.get(label, label)


def _fold(name):
    """A name to compare by: no accents, dots, "Jr." or case (Andrés Galarraga, Cal Ripken Jr.)"""
    import unicodedata
    n = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower().replace(".", "")
    return " ".join(w for w in n.split() if w not in ("jr", "sr", "ii", "iii"))


ALL_TIME_MOST = 50  # how far down each all-time list goes


def all_time(save, db, careers=None):
    """{label: [(total, name, key or None)]}: each MILESTONES stat's all-time list, the best ALL_TIME_MOST: the careers
    in the save (the 2005 players' real seasons and the dynasty's, and the players it made) among the ones who had
    retired by 2004 (alltime05). A retired player who is in the save too counts once, from the save."""
    import alltime05 as A
    car = careers if careers is not None else (save.get("careers") or {})
    names = save.get("names") or {}
    # (the ones who retired in this dynasty: their keys went to new players, and their careers with them. As League
    # News last saw them (the ledger's), or, retired before it looked, their real careers through 2004)
    left = {}
    here = {_fold(n) for n in names.values() if n}
    for k in getattr(db, "recycled", ()):
        n = " ".join(f"{db._all[0][k].get(0, '')} {db._all[0][k].get(1, '')}".split())
        if n and _fold(n) not in here:
            for label, t in (getattr(db, "real", None) or {}).get(k, {}).items():
                left.setdefault(label, {})[_fold(n)] = (n, t)
    for label, rows_ in ((save.get("ledger") or {}).get("greats") or {}).items():
        for n, t in rows_.items():
            if _fold(n) not in here and t >= left.get(label, {}).get(_fold(n), ("", 0))[1]:
                left.setdefault(label, {})[_fold(n)] = (n, t)
    out = {}
    for side, stat, label, _, _ in MILESTONES:
        mine = [(c[stat], names.get(k) or db.name(k) or "", k) for k, c in car.get(side, {}).items() if c[stat] > 0]
        have = {_fold(n) for _, n, _ in mine if n}
        mine += [(t, n, None) for f, (n, t) in left.get(label, {}).items() if t > 0 and f not in have]
        have |= set(left.get(label, {}))
        rows = mine + [(t, n, None) for n, t in A.RETIRED.get(label, []) if _fold(n) not in have]
        rows.sort(key=lambda r: (-r[0], r[1]))
        out[label] = rows[:ALL_TIME_MOST]
    return out


def record_greats(led, save, db):
    """The careers on the all-time lists, kept in the ledger ({label: {name: total}}): when a player retires the save
    loses his. True when the ledger changed."""
    greats = led.setdefault("greats", {})
    before = json.dumps(greats, sort_keys=True)
    for label, rows in all_time(dict(save, ledger=None), db).items():
        for t, n, k in rows:
            if k is not None and n:
                greats.setdefault(label, {})[n] = t
    return json.dumps(greats, sort_keys=True) != before


def all_time_rank(rows, total):
    """Where a total ranks on a list (1 is the top; ties share a rank)"""
    return 1 + sum(1 for t, _, _ in rows if t > total)


def climbing(save, db, lists, near_reach=1):
    """[(key, team, label, passing name, their total, to go, rank once past)]: the active players within reach (as the
    milestones count it) of passing a retired great on an all-time list, closest first"""
    on = {k: db.franchises[i] for i, ks in save["rosters"].items() if i < len(db.franchises) for k in ks}
    car = save.get("careers") or {}
    out = []
    for side, stat, label, _, reach in MILESTONES:
        rows = lists.get(label, [])
        for k, c in car.get(side, {}).items():
            team = on.get(k)
            if team is None:
                continue
            have = c[stat]
            above = [r for r in rows if r[0] > have and r[2] is None and r[0] - have <= reach * near_reach]
            if above:
                t, n, _ = min(above, key=lambda r: r[0])
                out.append((k, team, label, n, t, t - have, all_time_rank(rows, t)))
    reach = {x_[2]: x_[4] for x_ in MILESTONES}
    out.sort(key=lambda z: (z[6], z[5] / reach[z[2]]))
    return out


def _rosters(x):
    """{franchise index 0-29: [player keys]}: the 25 on each big-league club, from the roster blocks (FORMAT_NOTES
    3.1: 4 lineup units, then 25 player keys), in the franchises' order."""
    import dynasty05 as DY
    with DY._in_lib():
        import xb2gc as X
    try:
        st = X._blocks(x, X.KEYX, X.SIG_X, 0x38CB)
    except AssertionError:
        return {}
    return {k: [p for p in struct.unpack_from("<25I", x, st[k] + 192) if p and p != 0xFFFFFFFF] for k in range(30)}


def _ratings(x):
    """{player key: (contact, power vs left-handers, contact, power vs right-handers)}: the hitting ratings, tagged
    tables 9 (vs LHP) and 10 (vs RHP), 3250 records of 16 bytes after the tag, by the player key list's record:
    bits 0-6 contact, 7-13 power (FORMAT_NOTES 3.3; checked against the database's lhattrib/rhattrib columns 2 and
    3, 0.84 alike, and Uribe's on the game's screen). They change between seasons, not during one."""
    import dynasty05 as DY
    with DY._in_lib():
        import tablesconv as T
    try:
        tg = T.tags(x, T.TX)
        start = next(a for a in range(tg[6], tg[6] + 1024, 4) if struct.unpack_from("<II", x, a) == (3250, 3250))
        if tg[10] - tg[9] != 4 + 16 * 3250:
            return {}
        out = {}
        for i in range(3250):
            k, r = struct.unpack_from("<II", x, start + 8 + 12 * i)
            if r >= 3250:
                continue
            vl = int.from_bytes(x[tg[9] + 4 + 16 * r:tg[9] + 8 + 16 * r], "little")
            vr = int.from_bytes(x[tg[10] + 4 + 16 * r:tg[10] + 8 + 16 * r], "little")
            out[k] = (vl & 127, (vl >> 7) & 127, vr & 127, (vr >> 7) & 127)
        return out
    except (StopIteration, IndexError, struct.error):
        return {}


def _pitch_ratings(x):
    """{player key: dict(stamina, fb (control, velocity), pitches [(control, velocity)] (pitches 2-5, the ones he
    throws))}: the pitching ratings, the 20-byte records after the 1800-entry stats key list (header (1800, used),
    then (key, row, row) a player) in tagged region 16-17, by that list's row: bits 32-38 stamina, 45 and 52 the
    fastball's control and velocity, then each other pitch 25 bits on from 64 (movement, control at +7, velocity at
    +14), each pitch's type four bits before it (bits 59, 85, 110, 135: 0 none, 1 changeup, 2 curveball, 6
    slider, 8 two-seam fastball, 10 circle change ...). Checked against the game's Edit Player screen (Carpenter 85 stamina, 94/96 fastball, curve 75/72, 2-seam
    90/91, change 74/77; Greinke 97 stamina) and the database's pitcher.dat (0.72-0.88 alike in 2007)."""
    import dynasty05 as DY
    with DY._in_lib():
        import tablesconv as T
    try:
        tg = T.tags(x, T.TX)
        lo, hi = tg[16], tg[18]
        start = None
        for a in range(lo, hi - 32, 4):
            cap_, n = struct.unpack_from("<II", x, a)
            if cap_ == 1800 and 0 < n <= 1800:
                k, r1, r2 = struct.unpack_from("<III", x, a + 8)
                if r1 == r2 and r1 < 1800:
                    start = a + 8
                    break
        if start is None:
            return {}
        base = start + 12 * 1800
        if base + 20 * 1800 > len(x):
            return {}
        out = {}
        for i in range(1800):
            k, r1, r2 = struct.unpack_from("<III", x, start + 12 * i)
            if r1 != r2 or r1 >= 1800:
                continue
            v = int.from_bytes(x[base + 20 * r1:base + 20 * r1 + 20], "little")
            f = lambda p_: (v >> p_) & 127
            if not f(45) or not f(52):
                continue  # (a hitter's row: no fastball)
            slots = [(p_, t_) for p_, t_ in ((64, 59), (89, 85), (114, 110), (139, 135))
                     if (v >> t_) & 15 and f(p_ + 7)]  # (a pitch type of 0: none, whatever follows)
            out[k] = dict(stamina=f(32), fb=(f(45), f(52)), pitches=[(f(p_ + 7), f(p_ + 14)) for p_, t_ in slots],
                          types=[(v >> t_) & 15 for p_, t_ in slots], moves=[_rating_15(f(p_) & 15) for p_, t_ in slots])
            # (each pitch's overall, as the player card shows it beside the pitch: about 36.8 + 0.311 movement + 0.274
            # control + 0.021 velocity; within 3 points of the card for 24 pitches of seven Royals, 2009)
            out[k]["overall"] = [round(36.8 + 0.311 * m_ + 0.274 * c_ + 0.021 * v_)
                                 for m_, (c_, v_) in zip(out[k]["moves"], out[k]["pitches"])]
        return out
    except (StopIteration, IndexError, struct.error):
        return {}


def pitch_score(r):
    """one number for a pitcher's stuff: half his fastball (control and velocity), half his two best other pitches"""
    fb = sum(r["fb"]) / 2
    oth = sorted((sum(q) / 2 for q in r["pitches"]), reverse=True)[:2]
    return 0.5 * fb + 0.5 * (sum(oth) / len(oth) if oth else 0.8 * fb)


def read_ratings(data):
    """Only the hitting ratings of a save (a backup's, to compare)"""
    return _ratings(_payload(data)[2])


def read_before(data):
    """A backup's hitting ratings, contracts and pitching ratings (last season's, to compare): (ratings, contracts,
    pitch ratings, names, rosters)"""
    x = _payload(data)[2]
    pl = _players(x)
    return _ratings(x), pl[2], _pitch_ratings(x), pl[0], _rosters(x)


ROLE_KEYS = ("SP", "LR", "MR", "SU", "CP")

# a player's status (the role he expects, f32: FORMAT_NOTES "Player mood") and how the game scores his playing time
# against it (default.xbe 0x45FBA0): the parts of his happiness that League News and the Save Editor show
STATUS_LEVELS = ("MLB", "AAA", "AA", "A")
STATUS_HIT = ("Indispensable", "Everyday", "Situational", "Backup")
STATUS_PIT = ("Ace", "Starter", "Spot Starter", "Closer", "Relief")
PA_MARKS = (4.2, 3.5, 2.65, 1.35)  # (plate appearances a team game: Indispensable, Everyday, Situational, Backup)
# the Dynasty Adjustments' choices for hitters (playing_time_hitters; dynasty_data.cpp has the same): 100 the game's
HITTER_MARKS = {100: PA_MARKS, 1: (4.0, 3.0, 2.0, 1.0), 2: (3.5, 2.5, 1.5, 0.5), 3: (4.4, 3.8, 3.0, 1.5)}
# a pitcher's marks by each 20 team games (0x5AF174): starts to be an Ace in the rotation, starts to be a Starter or a
# Spot Starter out of it, games to be Relief
PT_MARKS = ((1, 4, 8, 12, 16, 20, 24, 28, 32), (1, 3, 7, 10, 13, 17, 20, 23, 27), (1, 1, 3, 5, 7, 9, 11, 13, 15),
            (1, 7, 16, 25, 34, 43, 52, 60, 68))


def role_check(code, pitcher, games, s, rotation=False, hitters=100, pitchers=100, closers=0.2):
    """How the game scores a big-leaguer's role (0x45FBA0): code his status (f32), games his club's, s his season in
    the big leagues (ab, bb, sf; g, outs, sv, and gs and bs from the season table: _pitch_now), rotation whether he's
    in his club's; hitters the Dynasty Adjustments' choice (HITTER_MARKS, or custom marks), pitchers its percent of
    the game's marks (or custom ones); closers the save chances a game a Closer needs (0.2 the game's; the Dynasty
    Adjustments' experimental setting changes it in the game through a hook). dict(earned (0 = Indispensable/Ace ... past the last: below it), score 0-24 (13
    before 15 games), pa (a game), starts, innings)"""
    names = STATUS_PIT if pitcher else STATUS_HIT
    n = len(names)
    b = min(games // 20, 8)
    pa = None
    starts, ip = s.get("gs"), s.get("outs", 0) // 3
    if not pitcher:
        pa = (s.get("ab", 0) + s.get("bb", 0) + s.get("sf", 0)) / games if games else 5.0
        marks = hitters if isinstance(hitters, (tuple, list)) else HITTER_MARKS.get(hitters, PA_MARKS)
        earned = next((i for i, m in enumerate(marks) if pa > m), n + 4 if games > 20 else 0)
    else:
        if isinstance(pitchers, (tuple, list)):  # (custom: by the 40th game, an Ace's starts, a Starter's and a
            # Spot Starter's out of the rotation, a reliever's innings; the game's tables made those over theirs)
            a, b_, c, d = (max(1, int(t[b] * v / t[2] + 0.5)) for t, v in zip(PT_MARKS, pitchers))
        else:
            a, b_, c, d = (max(1, int(t[b] * pitchers / 100 + 0.5)) for t in PT_MARKS)
        g, outs = s.get("g", 0), s.get("outs", 0)
        if starts is None:  # (no season table: estimated, 15 outs a start and 3 a relief outing)
            starts = max(0, min(g, round((outs - 3 * g) / 12))) if g else 0
        if rotation:
            earned = 0 if starts >= a else 1
        elif starts >= b_:
            earned = 1
        elif starts >= c:
            earned = 2
        elif games and (s.get("sv", 0) + s.get("bs", 0)) / games >= closers:
            earned = 3
        else:
            earned = 4 if ip > d else 5 if ip > d // 2 else 6
    if games < 15:
        score = 13
    elif earned <= 1:
        score = 24
    else:
        d_ = code - earned
        score = 24 if d_ >= 2 else 18 if d_ == 1 else 13 if d_ == 0 else 8 if d_ == -1 else 0
    return dict(earned=earned, score=score, pa=pa, starts=starts, innings=ip)


# ---- the rest of a player's happiness (default.xbe 0x474BF0; FORMAT_NOTES "Player mood") -----------------------------
# the four parts' weights by his f1B (0-3): individual, team, role, contract (0x636098), and the early-season ones
# (0x6360D8): before his club's 15th game the weights slide from these to his row
MOOD_WEIGHTS = ((0.3, 0.05, 0.3, 0.35), (0.3, 0.15, 0.3, 0.25), (0.25, 0.3, 0.25, 0.2), (0.25, 0.4, 0.2, 0.15))
MOOD_EARLY = (0.2, 0.2, 0.2, 0.4)
# names for the four kinds (the game never names or shows them: MVP05-Plus's, by what each weighs most)
PERSONALITIES = ("Contract first", "Role first", "Balanced", "Team first")
# the team part by his club's expectation (the team record's field 0x37, 0-7: 0 expected to win, 5 rebuilding) and its
# winning percentage (over .600, .550, .500, .475, .425, .375, then the rest: 0x6360E8, 0x5AF10C)
TEAM_WIN_MARKS = (0.6, 0.55, 0.5, 0.475, 0.425, 0.375, 0.0)
TEAM_PART = ((12, 8, 4, 2, 0, 0, 0), (13, 11, 8, 4, 2, 0, 0), (14, 12, 10, 9, 6, 3, 0), (15, 14, 12, 10, 9, 6, 0),
             (15, 14, 12, 10, 9, 9, 0), (15, 14, 13, 11, 9, 8, 0), (0, 0, 16, 12, 8, 4, 0), (0, 0, 18, 16, 12, 8, 4))
# the contract part: f34 (his pay against what he asked: 0 at or under the least he'd take, 1 between, 2 what he
# asked), f35 (the years: 0 fewer than he asked, 2 as many), f36 (the role he was promised against the one he'd
# take: 2 the same, 3-4 bigger, 0-1 smaller): set when he signs (0x1B7F20)
CONTRACT_PAY, CONTRACT_YEARS = (0, 9, 17, 0), (0, 2, 4, 0)
CONTRACT_ROLE = (0, 1, 2, 3, 4, 0, 0, 0, 0, 8, 13, 18, 24, 0, 0, 0)


def _tier(v, x, f):
    """the game's grading of a number against what was expected of it (0x1D29C0): x expected (whole), h = f of it;
    over x + h 24, over x + h/2 15, under x - 2h 0, at least x - h/2 12, else 9"""
    h = int(x * f)
    if v > x + h:
        return 24
    if v > x + int(h / 2):
        return 15
    if v < x - 2 * h:
        return 0
    return 12 if v >= x - int(h / 2) else 9


def individual_part(pitcher, games, s, last=None, ratings=None, earned=None):
    """The individual part, 0-24 (0x4741D0): a hitter's season against what his ratings say (home runs per hit by
    his power 25%, his average by his contact 65%, steals per time on base by his speed 10%); a pitcher's against last season's, as
    much of it as his club's games so far (a closer: saves 60%, strikeouts 20%, ERA 40%; a reliever: strikeouts 40%,
    ERA 60%; the rest: wins 40%, strikeouts 20%, ERA 40%). ERA counts all or nothing: under last season's by less
    than 15% (25% for a reliever), full marks. s and last: his big-league numbers (h, ab, hr, tb, bb, sb; w, so, sv,
    er, outs); ratings: contact, power, speed (0-100, contact and power the average of the two hands)."""
    if not pitcher:
        r = ratings or {}
        p, c, sp = r.get("power", 50) / 100, r.get("contact", 50) / 100, r.get("speed", 50) / 100
        h_, ab, hr = s.get("h", 0), s.get("ab", 0), s.get("hr", 0)
        t1 = _tier(hr, int((0.4586 * p - 0.1627) * h_), 0.1)
        x = 0.28577 * c + 0.03953
        avg = h_ / ab if ab else 0.0
        t3 = 24 if avg > x * 1.04 else 15 if avg > x * 1.02 else 0 if avg < x * 0.92 else 12
        opp = h_ - int((s.get("tb", 0) - h_) / 4) + s.get("bb", 0)
        t4 = _tier(s.get("sb", 0), int((sp * sp * 0.25477 - 0.05553) * opp), 0.1)
        return round(t1 * 0.25 + t3 * 0.65 + t4 * 0.1, 1)
    last = last or {}
    k = games / 162
    def was(q, dflt):
        v = int(last.get(q, 0) * k)
        return v if v else dflt
    def era(z):
        return 27 * z.get("er", 0) / z["outs"] if z.get("outs") else 0.0
    base = era(last) or 4.2
    now = era(s)
    if earned == 3:
        return round(_tier(s.get("sv", 0), was("sv", 10), 0.3) * 0.6 + _tier(s.get("so", 0), was("so", 100), 0.1) * 0.2
                     + (24 if now < base * 1.15 else 0) * 0.4, 1)
    if earned == 4:
        return round(_tier(s.get("so", 0), was("so", 100), 0.15) * 0.4 + (24 if now < base * 1.25 else 0) * 0.6, 1)
    return round(_tier(s.get("w", 0), was("w", 10), 0.2) * 0.4 + _tier(s.get("so", 0), was("so", 100), 0.1) * 0.2
                 + (24 if now < base * 1.15 else 0) * 0.4, 1)


def team_part(games, pct, expectation, bonus=4):
    """The team part, 0-25 (0x45F910): his club's winning percentage against what it's expected to do, plus a bonus
    from your own club's last game (0x5AF104: its grade, 0-10, and whether you won; lost with a grade under 4: 4, won:
    6; 4-6: 2 or 8; 7 or more: 0 or 10; a minor leaguer 8; kept in memory, not the save: 4 taken). 13 before 15
    games."""
    if games < 15:
        return 13
    i = next((i for i, m in enumerate(TEAM_WIN_MARKS) if pct > m), 6)
    return TEAM_PART[min(expectation, 7)][i] + bonus


def contract_part(f34, f35, f36):
    """The contract part, 0-25: his pay, years and promised role against what he asked for when he signed"""
    return CONTRACT_PAY[f34 & 3] + CONTRACT_YEARS[f35 & 3] + CONTRACT_ROLE[f36 & 15]


# What a player asks for in a contract talk (default.xbe 0x462720), in the game's units: 100 + 33 x the salary
# step (f18: $100K steps, so step 0 is $100K and 255 is $25.6M; the units run 100 to 8515)
ASK_SHARE = {"pitcher": 0.55, "infield": 0.27, "other": 0.41}  # how far from his pay now to his price he asks
LEAST_OFF = (0, 2, 4, 7)  # by personality (f1B), on top of 0-3 at random: the percent he'd come down


def contract_value(code, star, hit=None, pit=None):
    """The game's 0-1 value of a player (0x1BFC20, 0x19B400), the overall his price comes from. code: his position
    (f05); star: his star level (f16). hit: dict(contact_l, power_l, contact_r, power_r 0-100, speed 0-100, arm,
    accuracy, fielding 0-15 as kept); pit: dict(stamina, fb_control, fb_velocity 0-100, pitches [(movement 0-15,
    control 0-100)] after the fastball, up to a pitch type of 0). Each rating as a share of its top (velocity's is
    101, the 0-15 ones' 15); right-handed pitching counts twice left-handed."""
    s = (star + 1) * 0.025
    if code in (0, 10):
        p = pit or {}
        fb = (p.get("fb_control", 0) / 100 + p.get("fb_velocity", 0) / 101) * 0.5
        rest = [(m / 15 + c / 100) * 0.5 for m, c in p.get("pitches", ())]
        rest = sum(rest) / len(rest) if rest else 0
        st = p.get("stamina", 0) / 100
        v = fb * 0.25 + (st + rest) * 0.3 + s if code == 0 else fb * 0.3 + rest * 0.35 + st * 0.2 + s
    else:
        h = hit or {}
        con = (2 * h.get("contact_r", 0) + h.get("contact_l", 0)) / 300
        pw = (2 * h.get("power_r", 0) + h.get("power_l", 0)) / 300
        spd, arm, acc, fld = h.get("speed", 0) / 100, h.get("arm", 0) / 15, h.get("accuracy", 0) / 15, \
            h.get("fielding", 0) / 15
        case = (0, 1, 2, 3, 4, 3, 2, 3, 4, 2, 0, 3, 3, 3)[code] if 0 <= code <= 13 else 0
        if case == 1:    # C
            v = con * 0.25 + pw * 0.3 + (arm + acc) * 0.15 + s
        elif case == 2:  # 1B, LF, DH
            v = con * 0.4 + pw * 0.45 + s
        elif case == 3:  # 2B, SS, CF, IF, OF, UTIL
            v = con * 0.3 + pw * 0.2 + (fld + acc) * 0.1 + spd * 0.15 + s
        elif case == 4:  # 3B, RF
            v = (con + pw) * 0.3 + fld * 0.1 + arm * 0.15 + s
        else:
            v = 0.0
    return min(v, 1.0)


def contract_price(value, code):
    """What the game thinks he's worth (0x44BB80), in its units (100-8515), from his value (contract_value) and position"""
    import math
    if code in (0, 10):
        d = min(max(1200 * (1.1 - value), 0), 1200)
        p = math.exp(8.5 - 0.0000055 * d * d)
    else:
        d = min(max(1200 * (0.95 - value), 0), 1200)
        p = math.exp(9.5 - 0.1837 * math.sqrt(d)) if 1 <= code <= 5 else math.exp(9.0 - 0.1475 * math.sqrt(d))
    return min(max(p, 0), 8515)


def _ask_step(units):
    return min(max(int((max(units, 100) - 100) / 33), 0), 255)


def contract_ask(value, code, pay_step, signed, personality):
    """What he asks for in a contract talk (0x462720): dict(ask, least (lowest, highest): dollars a year, price).
    pay_step: f18; signed: under contract (then neither goes under his pay now); personality: f1B. The least he'll
    take has 0-3% at random in it, so it's a range."""
    cur = 33 * pay_step + 100
    share = ASK_SHARE["pitcher" if code in (0, 10) else "infield" if 1 <= code <= 5 else "other"]
    price = contract_price(value, code)
    ask = cur + (price - cur) * share
    least = []
    for r in (3, 0):
        lo = ask - ask * (r + LEAST_OFF[personality & 3]) * 0.01
        lo = 33 * _ask_step(lo) + 100
        least.append(max(lo, cur) if signed else lo)
    a = max(ask, cur) if signed else ask
    dollars = lambda u: (_ask_step(u) + 1) * 100_000
    return dict(ask=dollars(a), least=(dollars(least[0]), dollars(least[1])), price=dollars(price))


# How a CPU club judges a trade offered to it (default.xbe 0x495350, with Fair Trades on: 0x496710)
def trade_value(value, pay_step, age, star, tier):
    """One player's worth to a CPU club in a trade (0x44E380): his value (contract_value) squared counts most, then
    his pay (cheaper is better), his age (younger is better, from 19) and his star level. tier: the CPU club's payroll
    tier (team record field 0x36, team_tier_payroll, 0-5): a big-payroll club (0) leans on value, a small one (5)
    cares twice as much about pay and age."""
    k = (5 - tier) * 0.2
    w = 0.1 - 0.05 * k
    return (w * (1 - (pay_step + 1) / 256) + w * (1 - (age - 19) * 0.04) + value * value * (0.7 + 0.1 * k)
            + star * 0.25 * 0.05)


def cpu_takes_trade(gets, gives):
    """Whether a CPU club takes a trade (0x495350 returning 9): gets/gives lists of dict(worth (trade_value),
    on_block (on the CPU club's trading block), injured). dict(ok, gain, loss, why). More players on one side than
    the other also costs the side taking more a roster spot (the first player on its list x 0.8, 1.35 or 0.55): not
    counted here (the Save Editor's trades are even)."""
    if not gets or not gives:
        return dict(ok=False, gain=0, loss=0, why="empty")
    if any(p.get("injured") for p in gets + gives):
        return dict(ok=False, gain=0, loss=0, why="injured")
    gain = sum(p["worth"] for p in gets)
    loss = sum(p["worth"] - (0.05 if p.get("on_block") else 0) for p in gives)
    if gain - loss <= -0.03:
        return dict(ok=False, gain=gain, loss=loss, why="value")
    if (len(gets) > 1 or len(gives) > 1) and max(p["worth"] for p in gives) > max(p["worth"] for p in gets) + 0.1:
        return dict(ok=False, gain=gain, loss=loss, why="best player")
    return dict(ok=True, gain=gain, loss=loss, why="")


def player_mood(save, k, marks=(100, 100, 0.2)):
    """How the game sees a big-leaguer's happiness, from the save (read_save): dict(games, code (his status), pitcher,
    earned, use (his numbers: pa, starts, chances, innings), score (role, 0-24), happy (0-100), parts {individual,
    team, role, contract}, shares, on_block, personality); None outside a big-league club or a season. marks: the
    Dynasty Adjustments' playing time (playing_time_marks)."""
    club = save["placed"].get(k)
    rec = (save.get("records") or {}).get(club)
    if club is None or rec is None or k not in (save.get("status") or {}):
        return None
    games = sum(rec)
    pit = (save.get("pos_codes") or {}).get(k) in (0, 10)
    code = save["status"][k]
    rows = save["history"].get(k, [])
    if "_year" not in save:
        save["_year"] = max((r["year"] for rs in save["history"].values() for r in rs), default=0)
    year = save["_year"]
    now, last, anywhere = collections.Counter(), collections.Counter(), collections.Counter()
    for r in rows:
        if r["batter"] == pit:
            continue
        if r["year"] == year:
            anywhere.update(r["stats"])
        if r["team"] < 30:  # (the big leagues: the game's lines for these)
            if r["year"] == year:
                now.update(r["stats"])
            elif r["year"] == year - 1:
                last.update(r["stats"])
    if pit:
        now["gs"], now["bs"] = (save.get("pitch_now") or {}).get(k, (None, 0))
    st_ = ((save.get("clubs") or {}).get(club) or {}).get("roles", {}).get("SP", [])
    c = role_check(code, pit, games, now, pit and k in st_, *marks)
    kind, f34, f35, f36 = (save.get("mood_fields") or {}).get(k, (0, 2, 2, 2))
    rt = (save.get("ratings") or {}).get(k, (50, 50, 50, 50))
    ratings = dict(contact=(rt[0] + rt[2]) / 2, power=(rt[1] + rt[3]) / 2, speed=(save.get("speeds") or {}).get(k, 50))
    ind = individual_part(pit, games, now, last, ratings, c["earned"])
    w, l_ = rec
    team = team_part(games, w / (w + l_) if w + l_ else 0.0, (save.get("expect") or {}).get(club, 2))
    cont = contract_part(f34, f35, f36)
    played = (anywhere["g"] / 4) if pit else (anywhere["ab"] + anywhere["bb"] + anywhere["sf"]) / 50
    block = k in ((save.get("blocks") or {}).get(club) or [])
    h = happiness(kind, games, (ind, team, c["score"], cont), played, block)
    return dict(games=games, code=code, pitcher=pit, earned=c["earned"], score=c["score"], happy=h["total"],
                pa=c["pa"], starts=c["starts"], innings=c["innings"], chances=now["sv"] + now["bs"],
                parts=dict(individual=ind, team=team, role=c["score"], contract=cont), shares=h["weights"],
                on_block=block, personality=kind, deal=(f34, f35, f36))


def club_moods(save, marks=(100, 100, 0.2)):
    """{franchise index: (chemistry, {key: player_mood})} for the 30 big-league clubs, their 25 (rosters); kept in
    save["_moods"] once worked out"""
    if save.get("_moods") is not None:
        return save["_moods"]
    out = {}
    stars = save.get("stars") or {}
    for i in range(30):
        moods = {}
        for k in (save.get("rosters") or {}).get(i, []):
            m = player_mood(save, k, marks) if k else None
            if m:
                moods[k] = m
        if moods:
            out[i] = (chemistry([(m["happy"], stars.get(k, 0)) for k, m in moods.items()]), moods)
    save["_moods"] = out
    return out


def chemistry(moods):
    """A club's team chemistry, 0-100 (0x474FB0): its players' happiness, each counted by (star level + 1) squared,
    so a 5-star counts 25 times a 1-star. moods: [(happiness, star level 0-4)]. 70 for no players. The game turns it
    into a nudge to your club's ratings in every game it plays (0x1B5940, 0x1B4870): (chemistry - 50) / 50 x 7%,
    up to 7% better at 100 and 7% worse at 0, and the other club the other way; CPU against CPU, none."""
    w = sum((st + 1) ** 2 for _, st in moods)
    return round(sum(h * (st + 1) ** 2 for h, st in moods) / w) if w else 70


def happiness(kind, games, parts, played_enough=1.0, on_block=False):
    """His happiness 0-100 from the four parts (individual, team, role, contract: each out of 25): weighted by his
    kind (f1B, MOOD_WEIGHTS), the individual part as much as he's played (all of it from 4 games pitched or 50 plate
    appearances at any level), the rest sliding in from MOOD_EARLY before 15 games; the role part also scales the
    individual and team parts (half, to all of them at a full role score). On his club's trading block, 15 nearer 50.
    dict(total, weights (each part's share), parts)"""
    row = MOOD_WEIGHTS[kind & 3]
    k = min(games, 15) / 15
    w = [row[0] * min(1.0, played_enough)] + [row[i] * k + MOOD_EARLY[i] * (1 - k) for i in (1, 2, 3)]
    ind, team, role, cont = parts
    m = 0.5 + 0.5 * role / 25
    got = ind * w[0] * m + team * w[1] * m + role * w[2] + cont * w[3]
    most = 25 * sum(w)
    total = 100 * got / most if most else 50.0
    if on_block:
        total += 15 if total < 50 else -15
    total = max(0.0, min(100.0, total))
    return dict(total=round(total), weights=[round(v / sum(w), 2) for v in w], parts=parts)


PT_CUSTOM_HIT = ("playing_time_custom_1", "playing_time_custom_2", "playing_time_custom_3", "playing_time_custom_4")
PT_CUSTOM_PIT = ("playing_time_custom_ace", "playing_time_custom_starter", "playing_time_custom_spot",
                 "playing_time_custom_relief")


def playing_time_marks(root):
    """the Dynasty Adjustments' playing time, from the settings file beside the game: (hitters, pitchers, closers) as
    role_check takes them (closers: playing_time_closers, save chances a game in hundredths, 20 the game's). 100 the game's; hitters 1-3 a set of the Launcher's; 0 custom, then hitters' four
    plate appearances a game (the settings keep hundredths) and pitchers' four marks by the 40th game (an Ace's
    starts, a Starter's, a Spot Starter's, a reliever's innings)"""
    cfg = {}
    try:
        with open(os.path.join(root, "mvp05-settings.toml"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r"\s*(playing_time_\w+)\s*=\s*(\d+)", line)
                if m:
                    cfg[m.group(1)] = int(m.group(2))
    except (OSError, TypeError):
        pass
    hit, pit = cfg.get("playing_time_hitters", 100), cfg.get("playing_time_pitchers", 100)
    closers = cfg.get("playing_time_closers", 20) / 100 or 0.2
    if hit == 0:
        v = [cfg.get(k, 0) / 100 for k in PT_CUSTOM_HIT]
        hit = tuple(v) if all(v) else 100
    if pit == 0:
        v = [cfg.get(k, 0) for k in PT_CUSTOM_PIT]
        pit = tuple(v) if all(v) else 100
    return hit, pit, closers


def chemistry_effect(root):
    """the Dynasty Adjustments' chemistry_effect: the most team chemistry moves a club's ratings in a game, in percent
    (7 the game's)"""
    try:
        with open(os.path.join(root, "mvp05-settings.toml"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r"\s*chemistry_effect\s*=\s*(\d+)", line)
                if m:
                    return 7 * int(m.group(1)) / 100
    except (OSError, TypeError):
        pass
    return 7.0


def status_name(code, pitcher):
    names = STATUS_PIT if pitcher else STATUS_HIT
    q, r = divmod(code, len(names))
    return f"{STATUS_LEVELS[q] if q < len(STATUS_LEVELS) else '?'} {names[r]}"

LINE_POS = ("P", "C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH")


def _pitch_now(x):
    """{key: (starts, blown saves)} this season in the big leagues: tagged table 21, the season's pitching (12 bytes a
    pitcher by his row in the 1800-entry key list; G bits 0-7, IP 8-16, thirds 17-18, W 19-24, L 25-31, R 32-39, ER
    40-47, SV 48-54, blown saves 55-60, starts 64-69, checked against the history's lines of 324 big-league
    pitchers; the game's pitching stats 0-9 in that order, R 5 ... starts 9). Table 18 is last season's alike."""
    import dynasty05 as DY
    with DY._in_lib():
        import tablesconv as T
    try:
        tg = T.tags(x, T.TX)
        for a in range(tg[16], tg[18] - 32, 4):
            cap_, n = struct.unpack_from("<II", x, a)
            if cap_ == 1800 and 0 < n <= 1800:
                k, r1, r2 = struct.unpack_from("<III", x, a + 8)
                if r1 == r2 and r1 < 1800:
                    start = a + 8
                    break
        else:
            return {}
        out = {}
        for i in range(1800):
            k, r1, r2 = struct.unpack_from("<III", x, start + 12 * i)
            if r1 == r2 and r1 < 1800 and k:
                r = int.from_bytes(x[tg[21] + 4 + 12 * r1:tg[21] + 16 + 12 * r1], "little")
                if r & 255:
                    out[k] = ((r >> 64) & 63, (r >> 55) & 63)
        return out
    except (struct.error, IndexError, TypeError):
        return {}


def _club_state(x):
    """{franchise index 0-29: dict(roles={SP LR MR SU CP: [keys]}, lineups=[four [[key, position]...] in batting
    order: vs RHP with DH, vs RHP without, vs LHP with, vs LHP without; the pitcher's key the day's starter],
    block=[keys on the club's trading block])}: each big-league club's staff, lineups and trading block as the game
    has them (a roster block: FORMAT_NOTES 5, editor05's lineups(); the trading block the tail's three keys)"""
    import dynasty05 as DY
    with DY._in_lib():
        import xb2gc as X
    try:
        st = X._blocks(x, X.KEYX, X.SIG_X, 0x38CB)
    except AssertionError:
        return {}
    out = {}
    for i in range(30):
        try:
            o = st[i]
            keys = list(struct.unpack_from("<25I", x, o + 192))
            ok = lambda j: j < 25 and keys[j] not in (0, 0xFFFFFFFF)
            lineups = []
            for L in range(4):
                b = o + 48 * L
                slots = x[b:b + 10]
                order = struct.unpack_from("<9i", x, b + 12)
                lineups.append([[keys[slots[p]] if 0 <= p < 10 and ok(slots[p]) else None,
                                 LINE_POS[p] if 0 <= p < 10 else "?"] for p in order])
            n = struct.unpack_from("<I", x, o + 292)[0]
            p_ = o + 300 + 4 * n
            roles = {}
            for role, cap in zip(ROLE_KEYS, (5, 3, 4, 2, 1)):
                c = struct.unpack_from("<I", x, p_ + cap)[0]
                roles[role] = [keys[j] for j in x[p_ + cap + 8:p_ + cap + 8 + c] if ok(j)]
                p_ += cap + 8 + c
            tail = st[i + 1] - 45
            block = [k for k in struct.unpack_from("<3I", x, tail + 1) if k not in (0, 0xFFFFFFFF)]
            out[i] = dict(roles=roles, lineups=lineups, block=block)
        except (struct.error, IndexError, ValueError):
            continue
    return out


def _staff(x):
    """{franchise index 0-29: dict(rotation [keys], long [keys])}: each big-league club's pitching staff as the game
    sets it, from the roster block's first and third byte rings (FORMAT_NOTES 3.1: roster-slot numbers into its 25):
    the five-man rotation (checked: 148 of 150 average four innings a start or more) and the long relievers (8.7 outs
    an outing, few of them). The closer is the last ring's one pitcher (the roles are SP, LR, MR, SU, CP: every club's
    saves leader is its CP in a 2007 dynasty, 2.8 outs an outing; editor05's lineups())."""
    import dynasty05 as DY
    with DY._in_lib():
        import xb2gc as X
        import rosterblock as RB
    try:
        st = X._blocks(x, X.KEYX, X.SIG_X, 0x38CB)
    except AssertionError:
        return {}
    out = {}
    for i in range(30):
        try:
            blk = x[st[i]:st[i + 1]]
            keys = list(struct.unpack_from("<25I", blk, 192))
            o = 192 + 100
            n = struct.unpack_from("<I", blk, o)[0]
            o += 8 + 4 * n
            rings = []
            for cap in RB._caps(blk, o, False):
                idx = list(blk[o:o + cap])
                cnt = struct.unpack_from("<I", blk, o + cap)[0]
                o += cap + 8
                rings.append([keys[j] for j in idx[:cnt] if j < 25 and keys[j] not in (0, 0xFFFFFFFF)])
            out[i] = dict(rotation=rings[0], long=rings[2] if len(rings) > 2 else [])
        except (AssertionError, struct.error, IndexError):
            continue
    return out


def _all_stars(x):
    """{0 AL / 1 NL: dict(starters [(position, key)], dh key or None, pitchers [keys], reserves [keys])}: the All-Star
    teams, roster blocks 30 (AL) and 31 (NL), as the game has them now (they change during the season: May's are
    the leaders then). Slots 0-7 are the starters at C, 1B, 2B, 3B, SS, LF, CF and RF (checked against the
    players' positions: Mauer, Morneau, Mike Chavez, Eric Chavez, Tejada, Ramirez, Matsui, Guerrero), the first lineup's tenth byte the DH's slot
    (Ortiz), and the rest pitchers and reserves."""
    import dynasty05 as DY
    with DY._in_lib():
        import xb2gc as X
    try:
        st = X._blocks(x, X.KEYX, X.SIG_X, 0x38CB)
    except AssertionError:
        return {}
    out = {}
    pos = ("C", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
    for lg, i in ((0, 30), (1, 31)):
        try:
            keys = list(struct.unpack_from("<25I", x, st[i] + 192))
        except (struct.error, IndexError):
            continue
        ok = lambda k: k not in (0, 0xFFFFFFFF)
        dh = x[st[i] + 9]
        starters = [(p, keys[j]) for j, p in enumerate(pos) if ok(keys[j])]
        used = set(range(8)) | ({dh} if dh < 25 else set())
        rest = [keys[j] for j in range(8, 25) if j not in used and ok(keys[j])]
        out[lg] = dict(starters=starters, dh=keys[dh] if dh < 25 and ok(keys[dh]) else None, rest=rest)
    return out


def _trade_blocks(x):
    """{franchise index 0-29: [player keys]}: each big-league club's trading block, the game's (its Search Trading
    Blocks screen): up to three player keys, the three u32s after the first byte of the 45-byte tail that ends each
    roster block (FORMAT_NOTES 3.1; checked: the Rockies' Overbay, the Athletics' Sanchez, the Pirates' Shaffar,
    the Devil Rays' Wilson, the Mets' Matsui and the Rangers' Machado, as the screen lists them)."""
    import dynasty05 as DY
    with DY._in_lib():
        import xb2gc as X
    try:
        st = X._blocks(x, X.KEYX, X.SIG_X, 0x38CB)
    except AssertionError:
        return {}
    out = {}
    for i in range(30):
        tail = x[st[i + 1] - 45:st[i + 1]]
        out[i] = [k for k in struct.unpack_from("<3I", tail, 1) if k and k != 0xFFFFFFFF]
    return out


# EA's hidden bonus teams, the Burnaby Argonauts and Chimaera: they borrow players from the clubs and the free agents
# (24 of 25 and 13 of 25 are on a club too), so being on one isn't being on a club. Eleven of the Chimaera are Legends
# (Catfish Hunter, Buck Leonard, ...; a dynasty gives them made-up names), who aren't in the season
BONUS_TEAMS = (124, 125)
LEGENDS = {0x56a77db, 0xa7252af, 0x4e06d0b2, 0x52828382, 0x968f15c9, 0xa2b1b638, 0xaa72a555, 0xab0481d3, 0xb3a37e06,
           0xd7c3b59c, 0xf60322fb}


def _placed(x):
    """{player key: roster block (team) index}: every player on a team's roster block, the 30 big-league clubs and
    the farm teams (the All-Star teams, 30 and 31, left out): its 25, its second list (u32 n, u32, n keys) and the
    disabled list in the block's 45-byte tail (u8, 3 u32, 4 x (key, return day)), FORMAT_NOTES 3.1. The disabled list is
    where a hurt player's club is: he's off the 25, and his last trade or move may be seasons old (or no longer in
    the save's last 30 and 60), which put a player the Astros had signed with the club whose farm he'd once been in.
    And {player key: (roster block, the day he went on the list, 15 or 60)}: the disabled lists, which keep a healed
    player until his club activates him (his record's days left are 0 by then: Berroa, healed, still on Kansas City's
    list). The four places are the 15-day list's (the 1st and 3rd) and the 60-day list's (the 2nd and 4th); the day is
    when he went on (Kinney, hurt on April 30 for 90 days, on the 60-day list from May 1). The game's Disabled List
    screen counts the days left on it from the next game day: Berroa, on the 15-day list from April 20, 4 on May 1."""
    import dynasty05 as DY
    with DY._in_lib():
        import xb2gc as X
    try:
        st = X._blocks(x, X.KEYX, X.SIG_X, 0x38CB)
    except AssertionError:
        return {}, {}
    out, listed = {}, {}
    ok = lambda p: p and p != 0xFFFFFFFF
    for k in range(len(st) - 1):
        if k in (30, 31):
            continue
        b, end = st[k], st[k + 1]
        keys = list(struct.unpack_from("<25I", x, b + 192))
        n = struct.unpack_from("<I", x, b + 292)[0]
        if n <= 64 and b + 300 + 4 * n <= end - 45:
            keys += struct.unpack_from(f"<{n}I", x, b + 300)
        for i in range(4):
            p, back = struct.unpack_from("<II", x, end - 45 + 13 + 8 * i)
            if ok(p):
                keys.append(p)
                listed.setdefault(p, (k, back & 0xFFFF, 60 if i % 2 else 15))  # (back: the day he went on it)
        for p in keys:
            if ok(p):
                out.setdefault(p, k)
    return out, listed


# ---- the news ---------------------------------------------------------------------------------------------------
# the stretch run: the season's last 20% (10 games at least: a 64-game season's last 13, a 162-game one's last 33,
# about MLB's September)
STRETCH = 0.20
STRETCH_MIN = 10


def season_schedule(save, db):
    """(length {team: its games in the season}, played [(day, home, away, home won)] by day): the regular season, from
    the schedule (the All-Star Game left out). None, [] in the postseason (the schedule then holds the playoffs)."""
    if in_postseason(save):
        return None, []
    clubs = set(db.franchises)
    length = collections.Counter()
    played = []
    for g in save["games"]:
        h, a = g["home"], g["away"]
        if h not in clubs or a not in clubs:
            continue
        length[h] += 1
        length[a] += 1
        if g["played"]:
            played.append((g["day"], h, a, g["hr"] > g["ar"]))
    played.sort(key=lambda r: r[0])
    return dict(length), played


def race_numbers(wl, length, db):
    """The races from the standings {team: (W, L)} and each club's games in the season: dict(div {0-5: [rows]}, wc
    {0 AL / 1 NL: [rows]}, div_won, wc_won, out (sets of teams)). A row: dict(team, w, l, number): the leader's magic
    number (its wins and the runner-up's losses that clinch it: 0 clinched) or a chaser's elimination number (its
    losses and the leader's wins that end its chance: 0 eliminated). The wild card's race is the clubs leading no
    division; a club is out when it's eliminated from its division and from the wild card."""
    def pct(t):
        w, l = wl[t]
        return w / (w + l) if w + l else 0.0

    def rows_of(teams):
        teams = sorted(teams, key=lambda t: (-pct(t), -wl[t][0]))
        lead = teams[0]
        out = []
        for i, t in enumerate(teams):
            if i == 0:
                other = teams[1] if len(teams) > 1 else None
                n = max(0, length.get(lead, 0) + 1 - wl[lead][0] - (wl[other][1] if other else length.get(lead, 0)))
            else:
                n = max(0, length.get(t, 0) + 1 - wl[lead][0] - wl[t][1])
            out.append(dict(team=t, w=wl[t][0], l=wl[t][1], number=n))
        return out
    div = {dv: rows_of([t for t in db.franchises if int(db.teams[t].get(5, -1)) == dv]) for dv in range(6)}
    leaders = {rows[0]["team"] for rows in div.values()}
    wc = {lg: rows_of([t for t in db.franchises if int(db.teams[t].get(5, -1)) // 3 == lg and t not in leaders])
          for lg in (0, 1)}
    div_won = {rows[0]["team"] for rows in div.values() if rows[0]["number"] == 0}
    wc_won = {rows[0]["team"] for rows in wc.values() if rows[0]["number"] == 0}
    div_out = {r["team"] for rows in div.values() for r in rows[1:] if r["number"] == 0}
    wc_out = {r["team"] for rows in wc.values() for r in rows[1:] if r["number"] == 0}
    return dict(div=div, wc=wc, div_won=div_won, wc_won=wc_won, out=div_out & wc_out)


def race_days(save, db):
    """{team: {"div": day, "wc": day, "out": day}}: the day a club clinched its division or the wild card, or was
    eliminated, the season's played games replayed day by day (they add up to the save's standings exactly)."""
    length, played = season_schedule(save, db)
    if not length:
        return {}
    wl = {t: [0, 0] for t in db.franchises}
    out = collections.defaultdict(dict)
    i = 0
    while i < len(played):
        d = played[i][0]
        while i < len(played) and played[i][0] == d:
            _, h, a, hw = played[i]
            wl[h if hw else a][0] += 1
            wl[a if hw else h][1] += 1
            i += 1
        rn = race_numbers({t: tuple(v) for t, v in wl.items()}, length, db)
        for key, teams in (("div", rn["div_won"]), ("wc", rn["wc_won"]), ("out", rn["out"])):
            for t in teams:
                out[t].setdefault(key, d)
    if played and all(sum(v) == length[t] for t, v in wl.items()):
        # the season's over: a race still tied is settled by the final standings (the game's tie-break)
        last_day = played[-1][0]
        rn = race_numbers({t: tuple(v) for t, v in wl.items()}, length, db)
        for rows in rn["div"].values():
            out[rows[0]["team"]].setdefault("div", last_day)
        for rows in rn["wc"].values():
            out[rows[0]["team"]].setdefault("wc", last_day)
        made = {t for t, ev in out.items() if "div" in ev or "wc" in ev}
        for t in db.franchises:
            if t not in made:
                out[t].setdefault("out", last_day)
    return dict(out)


def stretch_run(length, wl):
    """In the stretch run: the most games any club has left is the season's last 20% or fewer (10 at least), with
    games played; the season's last day included."""
    if not length or not any(sum(v) for v in wl.values()):
        return False
    season = max(length.values())
    left = max(length[t] - sum(wl[t]) for t in length)
    return left <= max(STRETCH_MIN, math.ceil(STRETCH * season))


# Service time: a player is a free agent when his contract runs out only with six big-league seasons or more, as in
# MLB; with fewer his club controls him (arbitration from three, pre-arbitration before), so an "expiring" contract
# means nothing for free agency. As a trade candidate, though, an expiring deal counts from four seasons (a club
# shops a player who's getting expensive in arbitration): spy_jam's rule. The save's player history has every big-league season of a career (back
# before 2005), so a season with a big-league row counts as one. Use this for anything about contracts: the deadline,
# an offseason preview, the free agents to be.
FREE_AGENT_SEASONS = 6
TRADE_CANDIDATE_SEASONS = 4
ARBITRATION_SEASONS = 3


def service_seasons(save, db, k):
    """The big-league seasons in his career (a season with a row at one of the 30 clubs)."""
    return len({r["year"] for r in save.get("history", {}).get(k, []) if r["team"] < len(db.franchises)})


def contract_status(save, db, k, years):
    """ "final year" (a free agent after it: six seasons or more), "pre-arbitration" or "arbitration-eligible" (his
    club controls him, whatever his contract says), "N years left", or "" """
    if years == 1:
        n = service_seasons(save, db, k)
        if n >= FREE_AGENT_SEASONS:
            return "final year"
        return "arbitration-eligible" if n >= ARBITRATION_SEASONS else "pre-arbitration"
    return f"{years} years left" if years else ""


def free_agent_to_be(save, db, k, years):
    """A free agent when this season ends: his contract's last year, and six big-league seasons or more."""
    return years == 1 and service_seasons(save, db, k) >= FREE_AGENT_SEASONS


def expiring_trade_candidate(save, db, k, years):
    """His contract's last year, with four big-league seasons or more: a reason his club could move him."""
    return years == 1 and service_seasons(save, db, k) >= TRADE_CANDIDATE_SEASONS


# On pace: a season total, at the rate he's going, over 162 games (and over the season's own length when it's
# shorter), once his club's played a quarter of its games; shown when the 162-game pace reaches these
PACE = (("bat", "hr", "HR", 50), ("bat", "rbi", "RBI", 145), ("bat", "h", "hits", 220), ("bat", "sb", "steals", 65),
        ("pit", "w", "wins", 22), ("pit", "so", "strikeouts", 270), ("pit", "sv", "saves", 50))
PACE_FROM = 0.25
PACE_ONE = {"HR": "homer", "hits": "hit", "steals": "steal", "wins": "win", "strikeouts": "strikeout", "saves": "save"}  # (a 30-win pace)


def on_pace(stats, season_len):
    """[(key, team, label, so far, 162-game pace, the season's pace)], the most remarkable first (the pace against
    its mark), at most one line a player."""
    if not stats or stats.get("last_season") or stats.get("final"):  # (no pace before this season or after it)
        return []
    out = {}
    for side, stat, label, mark in PACE:
        for k, x in stats[side].items():
            g = stats["games"].get(x.team, 0)
            if not g or g < PACE_FROM * season_len or g >= season_len or not x[stat]:  # (done: no pace)
                continue
            pace = x[stat] * 162 / g
            if pace < mark:
                continue
            row = (pace / mark, k, x.team, label, x[stat], round(pace), round(x[stat] * season_len / g))
            if k not in out or row[0] > out[k][0]:
                out[k] = row
    return [r[1:] for r in sorted(out.values(), key=lambda r: -r[0])]


def race_spot(t, db, leader_gb, wildcard):
    """ "AL East Leader", "Wild Card Leader", "3 GB in AL Central", "9 GB in Wild Card": the nearer race"""
    wc = min((r.get("wcgb", 99) for lg in wildcard.values() for r in lg if r["team"] == t), default=99)
    dv = leader_gb.get(t, 99)
    dname = DIVISIONS[int(db.teams[t].get(5, 0))]
    return (f"{dname} Leader" if dv == 0 else "Wild Card Leader" if wc == 0 else
            f"{dv:g} GB in {dname}" if dv <= wc else f"{wc:g} GB in Wild Card")


WEEK_DAYS = (3, 14)  # players of the week: the previous edition 3 to 14 days before this one
SCOUT_DAYS = 14  # the scouts' reports on how players changed over the winter: the season's first two weeks


def players_of_week(save, db, stats):
    """The best hitter and pitcher in each league over about a week: since the backup nearest seven days before the
    newest game (save["week"], 3 to 14 days: with_backups; else the previous edition, save["prev"], when it's in that
    range), from this season's lines then and now: dict(since (a date), days, leagues {0/1: dict(hitter (key, team,
    line), pitcher (key, team, line))}) or None. Hitters: runs created, with 3 plate appearances a team game (12 at least);
    pitchers: runs saved against a 4.30 ERA, 2 outs a team game (12 at least)."""
    prev = save.get("week") or save.get("prev")
    if not prev or not stats or stats.get("last_season") or stats.get("final"):
        return None
    then = season_stats(prev, db)
    if not then or then.get("year") != stats.get("year") or then.get("last_season"):
        return None
    d0 = max((g["day"] for g in prev["games"] if g["played"]), default=None)
    d1 = max((g["day"] for g in save["games"] if g["played"]), default=None)
    if not d0 or not d1 or not WEEK_DAYS[0] <= d1 - d0 <= WEEK_DAYS[1]:
        return None
    team_games = collections.Counter()
    for g in save["games"]:
        if g["played"] and g["day"] > d0:
            team_games[g["home"]] += 1
            team_games[g["away"]] += 1
    out = best_between(then, stats, db, team_games)
    if not any(out.values()):
        return None
    return dict(since=day(d0), days=d1 - d0, leagues=out)


def best_between(then, stats, db, team_games, pa_a_game=3, outs_a_game=2):
    """each league's best hitter and pitcher from one set of season lines to a later one: {0/1: dict(hitter (key,
    team, line), pitcher (...), hitters / pitchers: the top three, (key, team, line, numbers))} (players_of_week,
    players_of_month). Hitters by runs created, pitchers by runs saved against a 4.30 ERA"""
    out = {0: {}, 1: {}}
    for side in ("bat", "pit"):
        best = {}
        for k, x in stats[side].items():
            d = collections.Counter(x)
            if k in then[side]:
                d.subtract(then[side][k])
            if any(v < 0 for v in d.values()):  # (his line got shorter: not the same man, or not the same run)
                continue
            lgi = int(db.teams.get(x.team, {}).get(4, -1))
            if lgi not in out:
                continue
            tg = team_games.get(x.team, 0)
            if side == "bat":
                pa = d["ab"] + d["bb"] + d.get("sf", 0)
                if pa < max(12, pa_a_game * tg) or not d["ab"]:
                    continue
                # (runs created: on base times bases, so a big month in a full share of at-bats beats a hot few)
                score = (d["h"] + d["bb"]) * d["tb"] / pa
                line = f"{d['h']}-for-{d['ab']}, {d['hr']} HR, {d['rbi']} RBI"
            else:
                if d["outs"] < max(12, outs_a_game * tg):
                    continue
                score = d["outs"] * 4.3 / 27 - d["er"]
                line = (f"{d['w']}-{d['l']}, " if d["w"] or d["l"] else "") + \
                    f"{d['outs'] // 3}.{d['outs'] % 3} IP, {d['er']} ER, {d['so']} K" + \
                    (f", {d['sv']} save{'s' if d['sv'] != 1 else ''}" if d["sv"] else "")
            best.setdefault(lgi, []).append((score, k, x.team, line, dict(d)))
        for lgi, rows in best.items():
            rows.sort(key=lambda r: -r[0])
            _, k, t, line, _ = rows[0]
            out[lgi]["hitter" if side == "bat" else "pitcher"] = (k, t, line)
            out[lgi]["hitters" if side == "bat" else "pitchers"] = [(k_, t_, l_, d_) for _, k_, t_, l_, d_ in rows[:3]]
    return out


class _Line(dict):
    """a season line from the ledger, with its club (as season_stats' lines have)"""
    team = None


def _snap_stats(snap):
    """the ledger's season lines back as season_stats' {"bat": {k: line}, "pit": {...}}"""
    out = {}
    for side in ("bat", "pit"):
        out[side] = {}
        for k, (t, d) in (snap or {}).get(side, {}).items():
            x = _Line(d)
            x.team = t
            out[side][int(k)] = x
    return out


def players_of_month(save, db, stats):
    """The best hitter and pitcher in each league over the month just ended, from League News' own month-end season
    lines (save["ledger"]["months"], kept a month at a time by update_ledger): told in the first ten days of the next
    month, and only when the month's lines reach its last game day (and the month before's its own, or it's the
    season's first month), so the month is whole. dict(month (1-12), year, leagues) or None"""
    months = (save.get("ledger") or {}).get("months") or {}
    played = sorted({g["day"] for g in save["games"] if g["played"]})
    if not played or not months or not stats or stats.get("final"):
        return None
    now = day(played[-1])
    prev_m = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
    key = f"{prev_m[0]}-{prev_m[1]:02d}"
    if key not in months or now.day > 10:
        return None
    in_month = [d for d in played if (day(d).year, day(d).month) == prev_m]
    if not in_month or months[key]["day"] < in_month[-1]:
        return None
    # (from the last month before it that had games: a short season's schedule can skip a month, and a month with
    # no games isn't the season's start)
    earlier = [d for d in played if d < in_month[0] and day(d).year == prev_m[0]]
    before_m = (day(earlier[-1]).year, day(earlier[-1]).month) if earlier else None
    bkey = f"{before_m[0]}-{before_m[1]:02d}" if before_m else None
    if before_m:
        earlier = [d for d in earlier if (day(d).year, day(d).month) == before_m]
        if bkey not in months or months[bkey]["day"] < earlier[-1]:
            return None
        then = _snap_stats(months[bkey])
    else:
        then = {"bat": {}, "pit": {}}  # (the season's first month: from nothing)
    team_games = collections.Counter()
    for g in save["games"]:
        if g["played"] and (day(g["day"]).year, day(g["day"]).month) == prev_m:
            team_games[g["home"]] += 1
            team_games[g["away"]] += 1
    out = best_between(then, _snap_stats(months[key]), db, team_games)
    if not any(out.values()):
        return None
    # (each club's record in the month, the majors only)
    records = collections.defaultdict(lambda: [0, 0])
    big = set(db.franchises)
    for g in save["games"]:
        if g["played"] and (day(g["day"]).year, day(g["day"]).month) == prev_m and g["home"] in big and \
                g["away"] in big and g["hr"] != g["ar"]:
            w, l_ = (g["home"], g["away"]) if g["hr"] > g["ar"] else (g["away"], g["home"])
            records[w][0] += 1
            records[l_][1] += 1
    return dict(month=prev_m[1], year=prev_m[0], leagues=out, records=dict(records),
                days=len({g["day"] for g in save["games"] if g["played"] and g["home"] in big and
                          (day(g["day"]).year, day(g["day"]).month) == prev_m}))


def read_ledger(root, save):
    """League News' own record of a dynasty (league news/box scores/<folder>-ledger.json): "months" (each month's
    newest season lines: {"YYYY-MM": {day, bat {key: [club, line]}, pit {...}}}) and "honors" (each player of the
    week or month named: [{kind, league, until, hitter, pitcher}]). Empty when there's none"""
    import saves05 as S5
    path = os.path.join(root, *BOX_FOLDER, S5.folder_id(save["name"], save["kind"]) + "-ledger.json")
    try:
        with open(path, encoding="utf-8") as f:
            led = json.load(f)
        return dict(months=led.get("months") or {}, honors=led.get("honors") or [],
                    predictions=led.get("predictions") or {}, form=led.get("form") or {},
                    seasons=led.get("seasons") or {}, trades=led.get("trades") or [], names=led.get("names") or {},
                    fa_picks=led.get("fa_picks") or {}, contracts=led.get("contracts") or {},
                    contracts_seen=led.get("contracts_seen") or [0, 0],
                    positions=led.get("positions") or {}, position_moves=led.get("position_moves") or [],
                    seconds=led.get("seconds") or {}, lines=led.get("lines") or {}, moods=led.get("moods") or {},
                    ids=led.get("ids") or {}, gone=led.get("gone") or {}, edits=led.get("edits") or {},
                    il=led.get("il") or {}, clubs_log=led.get("clubs_log") or {},
                    suspensions=led.get("suspensions") or {}, flags=led.get("flags") or {},
                    standings=led.get("standings") or {}, greats=led.get("greats") or {}, path=path)
    except (OSError, ValueError, AttributeError):
        return dict(months={}, honors=[], predictions={}, path=path)


def deal_kind(old, team, svc, years=2):
    """what a new deal is, against his last one (old: its club, and the seasons left on it now) and his club now:
    "signed" (with a new club as a free agent), "re-signed" (his own club, once his deal was up and he could leave),
    "extended" (his own club, with years left on his deal or before he could leave), "renewed" (a one-year deal
    before free agency: arbitration and the like)"""
    old_team, left = old
    if old_team is not None and team != old_team:
        return "signed"
    if left >= 1:
        return "extended"
    if svc >= FREE_AGENT_SEASONS:
        return "re-signed"
    return "renewed" if years <= 1 else "extended"


def record_contracts(led, save, db):
    """Each player's contracts as League News sees them, kept for good (led["contracts"] {player: [deal]}; a deal:
    season (its first), team, pay, years (its length, counting that season), kind (deal_kind; None: already running
    when League News first saw it, years then the seasons left), day (when it was seen)). A deal is new when its pay
    changes or it runs longer than the old one would; a trade keeps the deal. True when anything changed"""
    cts = save.get("contracts") or {}
    games = save.get("games") or []
    if not cts or not games:
        return False
    year = day(min(g["day"] for g in games)).year
    played = [g["day"] for g in games if g["played"]]
    today = max(played) if played else min(g["day"] for g in games) - 1
    mark = led.setdefault("contracts_seen", [0, 0])
    if [year, today] < mark:  # (an older save than one already read: nothing it says is new)
        return False
    big = len(db.franchises)
    club = {}
    for i, ks in save["rosters"].items():
        for k in ks:
            if i < big:
                club[k] = db.franchises[i]
            else:  # (a farm team's: its parent club's)
                club.setdefault(k, db.org_of.get(db.team_at(i), db.team_at(i)))
    store = led.setdefault("contracts", {})
    before = save.get("contracts_before") or {}
    was = {}  # (his club in that backup)
    for i, ks in (save.get("rosters_before") or {}).items():
        for k in ks:
            if i < big:
                was[k] = db.franchises[i]
            else:
                was.setdefault(k, db.org_of.get(db.team_at(i), db.team_at(i)))
    changed = False
    # (who came to his club by trade since the last look: his deal came with him, he didn't sign there)
    by_trade = collections.defaultdict(list)
    for tr in list(save.get("trades") or []) + list(led.get("trades") or []):
        for i, sd in enumerate(tr["sides"]):
            to = tr["sides"][1 - i]["team"]
            for k in sd["players"]:
                by_trade[k].append((tr["day"], db.org_of.get(to, to)))
    traded = lambda k, t, since: any(d_ >= since and to_ == t for d_, to_ in by_trade.get(k, ()))
    # (a winter deal recorded as his club keeping him, before League News looked at where he was last season: on a
    # new club it's that club's deal)
    for ks, deals in store.items():
        d = deals[-1]
        t0 = was.get(int(ks))
        if d["season"] == year and not d.get("live", True) and d.get("kind") in ("extended", "re-signed") and \
                t0 is not None and t0 != d["team"] and d.get("old"):
            d["kind"] = "signed"
            d["old"][2] = t0
            changed = True
    edits = led.get("edits") or {}
    for k, (pay, years) in cts.items():
        t = club.get(k)
        if t is None or not years:
            continue
        deals = store.get(str(k))
        if deals:
            last = deals[-1]
            left = last["years"] - (year - last["season"])  # (the seasons the last deal has left this season)
            if pay == last["pay"] and years <= max(left, 0) + 1:  # (the same deal, a season or a trade on)
                if last.get("now", last["team"]) != t:
                    last["now"] = t  # (traded: the deal goes with him)
                    changed = True
                continue
        ed = (edits.get(str(k)) or {}).get("contract")
        if ed and list(ed) == [pay, years]:  # (set in the Save Editor: no signing to report)
            del edits[str(k)]["contract"]
            store.setdefault(str(k), []).append(dict(season=year, team=t, pay=pay, years=years, kind=None, day=today,
                                                    edited=True))
            changed = True
            continue
        if deals:
            from_ = last.get("now", last["team"])
            if from_ != t and traded(k, t, last.get("seen", last["day"])):
                from_ = t
            kind = deal_kind((from_, left), t, service_seasons(save, db, k), years)
            old = [last["pay"], max(left, 0), last.get("now", last["team"])]
        elif k in before and before[k] != (pay, years) and not (before[k][0] == pay and years == before[k][1] - 1):
            # (first seen, with last season's backup to compare: a deal made this winter)
            # (his club then, when the backup says: traded or let go since, the deal is a new club's, not an extension)
            t0 = was.get(k, t)
            if t0 != t and traded(k, t, (datetime.date(year - 1, 10, 1) - DAY0).days):
                t0 = t
            kind = deal_kind((t0, before[k][1] - 1), t, service_seasons(save, db, k), years)
            old = [before[k][0], max(before[k][1] - 1, 0), t0]
        else:
            kind, old = None, None
        deal = dict(season=year, team=t, pay=pay, years=years, kind=kind, day=today)
        if old:  # (the deal it replaced: its pay, the seasons it had left, his club; his service then)
            deal.update(old=old, svc=service_seasons(save, db, k), live=bool(played) and not in_postseason(save))
        store.setdefault(str(k), []).append(deal)
        changed = True
    # the position each player is listed at (the game's, a move made in it included): a change is a move
    posl = led.setdefault("positions", {})
    moves = led.setdefault("position_moves", [])
    for k, code in (save.get("pos_codes") or {}).items():
        if k not in club or code not in range(0, 11):
            continue
        was = posl.get(str(k))
        if was == code:
            continue
        posl[str(k)] = code
        changed = True
        if was is not None and not ({was, code} <= {6, 7, 8}):  # (left to center field isn't news)
            moves.append(dict(player=k, old=was, new=code, day=today, season=year, team=club[k],
                              live=bool(played) and not in_postseason(save)))
    # his secondary position (the player info's second slot): a new one, his position unchanged, is a story too
    secl = led.setdefault("seconds", {})
    for k, sc in (save.get("sec_codes") or {}).items():
        code = (save.get("pos_codes") or {}).get(k)
        if k not in club or code in (0, 10, None) or sc in (0, 10):
            continue
        sc = None if sc == code else sc
        was = secl.get(str(k), "unseen")
        if was == sc:
            continue
        secl[str(k)] = sc
        changed = True
        moved = any(m["player"] == k and m["day"] == today and m.get("kind") != "second" for m in moves)
        if was != "unseen" and sc is not None and not moved:
            moves.append(dict(player=k, old=code, new=code, kind="second", was_second=was, second=sc, day=today,
                              season=year, team=club[k], live=bool(played) and not in_postseason(save)))
    led["contracts_seen"] = [year, today]
    return changed


def deals_of(led, k):
    """his deals as the ledger has them, oldest first: [dict(season, team, pay, years, kind, day)]"""
    return list(((led or {}).get("contracts") or {}).get(str(k), []))


def recycled_keys(led, save):
    """Each winter the game gives the keys of the players who retired (and of undrafted ones it lets go) to the new
    draft class: the same key, a new man. The ledger knows each key's man (led["ids"] {key: name}); when the save's
    name for a key isn't it, the old man's running records (his contracts, his mood, his positions, his place on our
    free agent board) are dropped, his name kept for the trades and seasons he's in (led["names"]), and the year noted
    (led["gone"] {key: [name, year]}): his archived season lines stop there. True when the ledger changed."""
    ids = led.setdefault("ids", {})
    names = save.get("names") or {}
    year = (save.get("history_year") or 0)
    if not year:
        try:
            year = max(r["year"] for rows in save["history"].values() for r in rows)
        except ValueError:
            year = 0
    changed = False
    gone = led.setdefault("gone", {})
    for k, n in names.items():
        sk = str(k)
        old = ids.get(sk)
        if old == n:
            continue
        ids[sk] = n
        changed = True
        if old is None:
            continue
        gone[sk] = [old, year]
        led.setdefault("names", {}).setdefault(sk, old)
        for part in ("contracts", "moods", "positions", "seconds"):
            (led.get(part) or {}).pop(sk, None)
        for picks in (led.get("fa_picks") or {}).values():
            if isinstance(picks, dict):
                picks.pop(sk, None)
    return changed


def record_il(led, save):
    """Each player's trips to a disabled list, as League News sees them from one save to the next (the save keeps
    only who's on one now, the game's log neither the placing nor the return): led["il"] {key: [dict(club (the
    roster block, 0-29 a big-league club), placed (day), length (15/60), kind (the injury, if he's still hurt), seen
    (the last day he was seen on it), off (the first day he was seen off it, else None))]}, a trip a season's
    long, all kept (a player's history of them). For the moves' stories: a call-up when a teammate went on the list,
    a send-down when one came off it.
    True if anything changed"""
    il = led.setdefault("il", {})
    played = [g["day"] for g in save["games"] if g["played"]]
    today = max(played) if played else None
    if today is None:
        return False
    kinds = {h["player"]: h.get("kind") for h in save.get("hurt", [])}
    listed = save.get("listed", {})
    changed = False
    for k, (i, placed, length) in listed.items():
        trips = il.setdefault(str(k), [])
        t = next((t for t in trips if t["placed"] == placed and t["club"] == i), None)
        if t is None:
            trips.append(dict(club=i, placed=placed, length=length, kind=kinds.get(k), seen=today, off=None))
            changed = True
        elif t["seen"] != today:
            t["seen"] = today
            if t.get("kind") is None and kinds.get(k) is not None:
                t["kind"] = kinds[k]
            changed = True
    for ks, trips in list(il.items()):
        for t in trips:
            if t["off"] is None and (int(ks) not in listed or listed[int(ks)][1] != t["placed"]) and today > t["seen"]:
                t["off"] = today
                changed = True
    return changed


def record_history(led, save):
    """What League News keeps from one run to the next for stories to draw on (each with the game day it was seen;
    nothing here writes a story yet):
      clubs_log {club 0-29: [dict(day, roles, lineups, block)]}: each club's pitching roles (SP LR MR SU CP), its four
        lineups and its trading block, a new entry when any of them changes (the last 1,200 kept): a new closer, a
        starter moved to the bullpen, a new leadoff man, a player put on the block or taken off it
      suspensions {key: [dict(club, start (first seen), days (left then), seen, off)]}: suspensions (injury kind 49)
      flags {key: [[day, top prospect, star power]]}: a change in either (the first run's are where they start)
      standings {day: {club: [w, l]}}: each club's record on each day it's run (all kept: half a KB a day)
    True if anything changed"""
    played = [g["day"] for g in save["games"] if g["played"]]
    today = max(played) if played else None
    if today is None:
        return False
    changed = False
    log = led.setdefault("clubs_log", {})
    for i, st in (save.get("clubs") or {}).items():
        entries = log.setdefault(str(i), [])
        now = dict(roles=st["roles"], lineups=st["lineups"], block=st["block"])
        last = entries[-1] if entries else None
        if last is None or any(json.dumps(last.get(f_), sort_keys=True) != json.dumps(now[f_], sort_keys=True)
                               for f_ in now):
            entries.append(dict(day=today, **now))
            del entries[:-1200]  # (about 1 KB each: 30 clubs' 1,200 at most some 34 MB, within the 50 MB allowed)
            changed = True
    sus = led.setdefault("suspensions", {})
    now_sus = {h["player"]: h for h in save.get("hurt", []) if h.get("kind") == 49}
    placed = save.get("placed", {})
    for k, h in now_sus.items():
        trips = sus.setdefault(str(k), [])
        t = trips[-1] if trips and trips[-1]["off"] is None else None
        if t is None:
            trips.append(dict(club=placed.get(k), start=today, days=h.get("days"), seen=today, off=None))
            changed = True
        elif t["seen"] != today:
            t["seen"] = today
            changed = True
    for ks, trips in sus.items():
        if trips and trips[-1]["off"] is None and int(ks) not in now_sus and today > trips[-1]["seen"]:
            trips[-1]["off"] = today
            changed = True
    flags = led.setdefault("flags", {})
    stars = save.get("stars") or {}
    for k, pr in (save.get("prospects") or {}).items():
        if k not in save.get("names", {}):
            continue
        now = [bool(pr), stars.get(k, 0)]
        rows = flags.setdefault(str(k), [])
        if not rows or rows[-1][1:] != now:
            rows.append([today] + now)
            changed = True
    table = led.setdefault("standings", {})
    if str(today) not in table and save.get("records"):
        table[str(today)] = {str(i): list(r)[:2] for i, r in save["records"].items()}
        changed = True
    return changed


def update_ledger(root, save, db):
    """this save's season lines into the ledger as its month's newest (a month's lines are replaced by a later
    save's from the same month, and never by an earlier one), and its contracts (record_contracts); the ledger, for
    players_of_month"""
    led = read_ledger(root, save)
    if recycled_keys(led, save):
        _write_ledger(led)
    if record_contracts(led, save, db):
        _write_ledger(led)
    if record_il(led, save) | record_history(led, save) | record_greats(led, save, db):
        _write_ledger(led)
    stats = season_stats(save, db)
    played = [g["day"] for g in save["games"] if g["played"]]
    if stats and played and not stats.get("last_season") and not in_postseason(save):
        d = max(played)
        dt = day(d)
        key = f"{dt.year}-{dt.month:02d}"
        if key not in led["months"] or led["months"][key]["day"] <= d:
            led["months"][key] = dict(day=d, **{side: {str(k): [x.team, {f: v for f, v in x.items() if v}]
                                                      for k, x in stats[side].items()} for side in ("bat", "pit")})
            _write_ledger(led)
    return led


def record_honors(save, news):
    """this edition's players of the week and of the month into the ledger's honors (once each), and the season's
    picks when this edition made them (articles05.prediction_articles)"""
    led = save.get("ledger")
    if not led:
        return
    if archive_season(save, news):
        led["dirty"] = True
    if led.pop("dirty", False):
        _write_ledger(led)
    have = {(h["kind"], h["league"], h["until"]) for h in led["honors"]}
    new = []
    wk = news.get("week")
    if wk and wk["days"] <= 8:
        until = (wk["since"] - DAY0).days + wk["days"]
        for lgi, b in wk["leagues"].items():
            if (("week", lgi, until)) not in have:
                new.append(dict(kind="week", league=lgi, until=until, hitter=(b.get("hitter") or [None])[0],
                                pitcher=(b.get("pitcher") or [None])[0]))
    mo = news.get("month")
    if mo:
        until = f"{mo['year']}-{mo['month']:02d}"
        for lgi, b in mo["leagues"].items():
            if ("month", lgi, until) not in have:
                new.append(dict(kind="month", league=lgi, until=until, hitter=(b.get("hitter") or [None])[0],
                                pitcher=(b.get("pitcher") or [None])[0]))
    if new:
        led["honors"] += new
        _write_ledger(led)


LINE_BAT = ("g", "ab", "h", "hr", "rbi", "r", "sb", "bb", "tb", "sf", "so")  # (the ledger's archived season lines)
LINE_PIT = ("g", "gs", "w", "l", "sv", "outs", "er", "bb", "so")


def archived_norms(save, db):
    """league_norms, with the ledger's own for the seasons it archived (taken when they were whole: years later the
    history has lost the players who've retired)"""
    out = league_norms(save["history"], db)
    now = max((y_ for y_, _ in out), default=0)  # (this season's are the save's: the ledger's are the last edition's)
    for y_, v_ in (((save.get("ledger") or {}).get("seasons")) or {}).items():
        for lgi, nm_ in (v_.get("norms") or {}).items():
            if str(y_).isdigit() and (int(y_) < now or (int(y_), int(lgi)) not in out):
                out[(int(y_), int(lgi))] = dict(nm_)
    return out


def archive_season(save, news):
    """What the game lets go of as the seasons pass, kept in the ledger for good (led["seasons"][year], led["trades"]):
    each season's final standings, its postseason series and champion, its award winners and Series MVPs, its big
    games (no-hitters, cycles, multi-homer days ...), its long injuries; every trade. Read again each edition, so a
    season's entry fills in as it's played and settles once it's over. True when anything changed"""
    led = save.get("ledger")
    stats = news.get("stats") or {}
    if led is None or not news.get("games"):
        return False
    before = json.dumps(led.get("seasons", {}), sort_keys=True, default=str) + str(len(led.get("trades", [])))
    regular = [g for g in news["games"] if g.get("played")]
    year = stats.get("year") or (day(min(g["day"] for g in news["games"])).year if news["games"] else None)
    if not year:
        return False
    sea = led.setdefault("seasons", {}).setdefault(str(year), {})
    db = news["db"]
    if not news.get("postseason") and regular:
        sea["standings"] = {str(r["team"]): [r["w"], r["l"], i] for i, d in enumerate(news["divisions"])
                            for r in d["rows"]}
        sea["length"] = news.get("season_len")
    elif news.get("postseason") and save.get("regular"):  # (the regular season's last standings, from its backup)
        recs = save["regular"].get("records", {})
        if recs:
            sea["standings"] = {str(t): [recs.get(i, (0, 0))[0], recs.get(i, (0, 0))[1],
                                         int(db.teams.get(t, {}).get(5, -1))]
                                for i, t in enumerate(db.franchises)}
    games_ = regular if not news.get("postseason") else [g for g in (save.get("regular") or {}).get("games", [])
                                                           if g.get("played")]
    if games_:  # (each pair of clubs' regular-season meetings: "a-b" (a < b): [a's wins, b's wins])
        h2h = {}
        for g in games_:
            if g["hr"] == g["ar"]:
                continue
            a_, b_ = sorted((g["home"], g["away"]))
            win = g["home"] if g["hr"] > g["ar"] else g["away"]
            h2h.setdefault(f"{a_}-{b_}", [0, 0])[win != a_] += 1
        sea["h2h"] = h2h
    if news.get("postseason"):
        series = []
        mvps = {(s_["series"][0], frozenset(s_["series"][1:])): s_.get("mvp") for s_ in news.get("stories", [])
                if s_.get("series") and s_.get("mvp")}
        for sr in news.get("playoffs") or []:
            e_ = dict(name=sr["name"], round=sr["round"], league=sr.get("league"), top=sr["top"], other=sr["other"],
                      wins={str(t): n for t, n in sr["wins"].items()}, winner=sr.get("winner"),
                      games=[list(game_key(g)) for g in sr["games"] if g["played"]])
            old = next((o for o in sea.get("postseason", []) if o["name"] == e_["name"] and {o["top"], o["other"]} ==
                        {e_["top"], e_["other"]}), None)
            if old and old.get("mvp"):
                e_["mvp"] = old["mvp"]
            if mvps.get((sr["name"], frozenset((sr["top"], sr["other"])))):
                e_["mvp"] = mvps[(sr["name"], frozenset((sr["top"], sr["other"])))]
            series.append(e_)
        if series:
            sea["postseason"] = series
            ws = next((x for x in series if x["name"] == "World Series" and x.get("winner")), None)
            if ws:
                sea["champion"] = ws["winner"]
                sea["runner_up"] = ws["other"] if ws["winner"] == ws["top"] else ws["top"]
                if "champion_roster" not in sea and ws["winner"] in db.franchises:  # (who won it, as it was then)
                    sea["champion_roster"] = list(save["rosters"].get(db.franchises.index(ws["winner"]), []))
    if stats.get("final") and news.get("awards"):
        sea["awards"] = {str(lgi): {prize: list(rows[0]) for prize, rows in races.items() if rows}
                         for lgi, races in news["awards"].items()}
    feats = sea.setdefault("feats", [])
    seen = {(f_["day"], f_["head"]) for f_ in feats}
    for s_ in news.get("stories", []):
        if s_["kind"] in ("No-hitter", "Big game") and (s_["day"], s_["head"]) not in seen:
            feats.append(dict(day=s_["day"], head=s_["head"], body=s_["body"], players=s_.get("players") or [],
                              teams=s_.get("raw_teams") or []))
            seen.add((s_["day"], s_["head"]))
    hurt = sea.setdefault("injuries", [])
    seen_h = {(h_["player"], h_["day"]) for h_ in hurt}
    for s_ in news.get("injuries", []):
        if s_.get("big_club") and s_.get("days", 0) >= 15 and s_.get("players"):
            key = (s_["players"][0], s_["day"])
            if key not in seen_h and not any(h_["player"] == key[0] and abs(h_["day"] - key[1]) <= 3 for h_ in hurt):
                hurt.append(dict(player=key[0], day=s_["day"], days=s_["days"], head=s_["head"], body=s_["body"]))
                seen_h.add(key)
    trades = led.setdefault("trades", [])
    have_t = {(t_["day"], tuple(sorted(k for sd in t_["sides"] for k in sd["players"]))) for t_ in trades}
    for t_ in save.get("trades", []):
        # (League News once dated a trade made in a long break a year early: that copy goes)
        d_ = day(t_["day"])
        who_ = sorted(k for sd in t_["sides"] for k in sd["players"])
        for old in [o for o in trades if 365 <= t_["day"] - o["day"] <= 366 and day(o["day"]).day == d_.day
                    and sorted(k for sd in o["sides"] for k in sd["players"]) == who_]:
            trades.remove(old)
        key = (t_["day"], tuple(sorted(k for sd in t_["sides"] for k in sd["players"])))
        if key not in have_t:
            trades.append(dict(day=t_["day"], sides=[dict(team=sd["team"], players=list(sd["players"]))
                                                    for sd in t_["sides"]]))
            have_t.add(key)
    # each season's league lines (for OPS+ and ERA+ years on, when the players behind them are gone from the history),
    # and the season lines, by club, of every player in an archived trade or a recorded deal: the player history
    # keeps a player's last 16 seasons and loses him when he's gone, and the look-back stories go back further
    lnorm = league_norms(save["history"], db)
    for (y_, lgi), v_ in lnorm.items():
        if y_ == year and v_.get("era"):
            sea.setdefault("norms", {})[str(lgi)] = {q: round(v_[q], 7) for q in ("obp", "slg", "era")}
    keep = {k for t_ in trades for sd in t_["sides"] for k in sd["players"]} | \
        {int(k) for k, ds in (led.get("contracts") or {}).items() if any(d.get("kind") in ("signed", "re-signed",
                                                                                         "extended") for d in ds)}
    lines = led.setdefault("lines", {})
    big = len(db.franchises)
    for k in keep:
        cut = ((led.get("gone") or {}).get(str(k)) or [None, 9999])[1]
        for r in save["history"].get(k, []):
            if r["year"] < 2005 or r["team"] >= big or not r["stats"] or r["year"] >= cut:
                continue
            st_ = r["stats"]
            row = lines.setdefault(str(k), {}).setdefault(str(r["year"]), {})
            key_ = f"{'b' if r['batter'] else 'p'}{db.franchises[r['team']]}"
            row[key_] = [st_.get(q, 0) for q in (LINE_BAT if r["batter"] else LINE_PIT)]
    names = led.setdefault("names", {})  # (each archived player's name, for when he's long gone from the database)
    for k in {k for f_ in feats for k in f_["players"]} | {h_["player"] for h_ in hurt} | \
            {k for t_ in trades for sd in t_["sides"] for k in sd["players"]} | \
            {x.get("mvp") for x in sea.get("postseason", []) if x.get("mvp")} | \
            {v[0] for lg_ in sea.get("awards", {}).values() for v in lg_.values()} | \
            {k for h_ in led.get("honors", []) for k in (h_.get("hitter"), h_.get("pitcher")) if k}:
        n_ = (news.get("names") or {}).get(k) or db.name(k)
        if n_ and str(k) not in names:
            names[str(k)] = n_
    return before != json.dumps(led.get("seasons", {}), sort_keys=True, default=str) + str(len(led.get("trades", [])))


def _write_ledger(led):
    try:
        os.makedirs(os.path.dirname(led["path"]), exist_ok=True)
        with open(led["path"] + ".part", "w", encoding="utf-8") as f:
            json.dump({"months": led["months"], "honors": led["honors"], "predictions": led.get("predictions") or {},
                       "seasons": led.get("seasons") or {}, "trades": led.get("trades") or [],
                       "names": led.get("names") or {}, "fa_picks": led.get("fa_picks") or {},
                       "contracts": led.get("contracts") or {}, "contracts_seen": led.get("contracts_seen") or [0, 0],
                       "positions": led.get("positions") or {}, "position_moves": led.get("position_moves") or [],
                       "seconds": led.get("seconds") or {}, "lines": led.get("lines") or {},
                       "moods": led.get("moods") or {}, "ids": led.get("ids") or {},
                       "gone": led.get("gone") or {}, "edits": led.get("edits") or {}, "il": led.get("il") or {},
                       "clubs_log": led.get("clubs_log") or {}, "suspensions": led.get("suspensions") or {},
                       "flags": led.get("flags") or {}, "standings": led.get("standings") or {},
                       "greats": led.get("greats") or {},
                       "form": {d_: v for d_, v in (led.get("form") or {}).items()
                                if int(d_) >= max(map(int, led.get("form") or {0: 0})) - 120}}, f)
        os.replace(led["path"] + ".part", led["path"])
    except (OSError, TypeError, ValueError):
        pass


WATCH_FROM = 0.40   # series to watch: from the season's last 40% (August in a 162-game season)


def series_to_watch(save, db, rec, leader_gb, wildcard, next_day, length, out, most=3, days=7):
    """The biggest series in the next week between clubs still in it: [dict(home, away, first, last, games, season
    (wins by each club this season), score)], the biggest first. A series: the same two clubs on consecutive days.
    Its size: how close both are to a playoff spot (games back of the nearer of the division and the wild card, against
    the games left), more for two clubs in the same division."""
    if not next_day or not length:
        return []
    clubs = set(db.franchises)
    left = {t: length.get(t, 0) - sum(rec[t]) for t in clubs}

    def gb(t):
        return min(leader_gb.get(t, 99), min((r.get("wcgb", 99) for lg in wildcard.values() for r in lg
                                              if r["team"] == t), default=99))

    def heat(t):  # 1 in first place, toward 0 as a club falls out of reach; 0 eliminated
        if t in out:
            return 0.0
        return max(0.0, 1 - gb(t) / max(4, 0.25 * left[t]))
    upcoming = sorted((g for g in save["games"] if not g["played"] and g["home"] in clubs and g["away"] in clubs
                       and next_day <= g["day"] < next_day + days), key=lambda g: g["day"])
    runs = {}
    for g in upcoming:
        pair = (g["home"], g["away"])
        r = runs.get(frozenset(pair))
        if r is None:
            runs[frozenset(pair)] = dict(home=g["home"], away=g["away"], first=g["day"], last=g["day"], games=1)
        elif g["day"] - r["last"] <= 1:
            r["last"], r["games"] = g["day"], r["games"] + 1
    season = collections.Counter()
    for g in save["games"]:
        if g["played"] and g["home"] in clubs and g["away"] in clubs:
            season[(g["home"] if g["hr"] > g["ar"] else g["away"], frozenset((g["home"], g["away"])))] += 1
    rows = []
    for pair, r in runs.items():
        a, b = r["home"], r["away"]
        h = heat(a) * heat(b)
        if not h:
            continue
        same = int(db.teams[a].get(5, -1)) == int(db.teams[b].get(5, -1))
        r["score"] = h * (1.5 if same else 1.0) * (0.6 + 0.2 * min(r["games"], 3))
        r["season"] = {a: season[(a, pair)], b: season[(b, pair)]}
        r["race"] = {t: race_spot(t, db, leader_gb, wildcard) for t in (a, b)}
        rows.append(r)
    rows.sort(key=lambda r: -r["score"])
    return rows[:most]


RETIRE_AGE = 38      # the retirement watch: this old, with a career this long (the game decides who retires)
RETIRE_SEASONS = 10


def money(v):
    """$13.0M, $800K"""
    if v >= 1_000_000_000:
        return f"${v / 1e9:.2f} billion"
    return f"${v / 1e6:.1f}M" if v >= 1_000_000 else f"${v // 1000}K" if v else ""


def offseason_line(r, db, PL, TM, lg, with_team=True):
    """ "Gary Sheffield, RF, KC, 38, $13.0M" for a free agent to be (or a retirement watch row: no pay)"""
    k, t = r["player"], r["team"]
    role = r.get("role")
    what = (ROLE_SHORT.get(role, role) + (f" ({r['hand']})" if role in ("SP", "RP", "CL") and r.get("hand") else "")
            if role else db.pos(k))
    bits = [x for x in (f"{r['age']}" if r.get("age") else "", money(r.get("pay", 0)),
                        f"{r['seasons']} seasons" if "pay" not in r else "") if x]
    team = f", {lg(t)}{TM(t, db.short(t))}" if with_team else ""
    return f"{PL(k)}, {html.escape(what or '')}{team}" + (f", {html.escape(', '.join(bits))}" if bits else "")


def offseason(save, db, stats, now):
    """The offseason preview: dict(free_agents [dict(player, team, role, hand, age, pay, seasons, value)], the best
    first: every big-leaguer in his contract's last year with six seasons or more (free_agent_to_be); retire
    [dict(player, team, age, seasons, value)]: big-leaguers 38 or older with ten seasons or more, the best known
    first (only
    who's old enough to think about it: the game decides); committed {team: (next season's salaries, players)}: the
    contracts running past this season)."""
    stats = stats or {"bat": {}, "pit": {}}
    contracts = save.get("contracts", {})
    fas, retire, committed = [], [], {}
    for i, keys in save["rosters"].items():
        if i >= len(db.franchises):
            continue
        t = db.franchises[i]
        signed = 0
        n = 0
        for k in keys:
            pay, years = contracts.get(k, (db.salary(k), 0))
            if years >= 2:
                signed += pay
                n += 1
            pit, bat = stats["pit"].get(k), stats["bat"].get(k)
            if free_agent_to_be(save, db, k, years):
                role, hand = player_role(db, k, pit)
                fas.append(dict(player=k, team=t, role=role or db.pos(k), hand=hand, age=db.age(k, now) or 0,
                                pay=pay, seasons=service_seasons(save, db, k),
                                value=player_value(db, k, bat, pit)))
            age = db.age(k, now) or 0
            n_seasons = service_seasons(save, db, k)
            if age >= RETIRE_AGE and n_seasons >= RETIRE_SEASONS:
                retire.append(dict(player=k, team=t, age=age, seasons=n_seasons,
                                   value=player_value(db, k, bat, pit)))
        committed[t] = (signed, n)
    fas.sort(key=lambda r: -r["value"])
    retire.sort(key=lambda r: (-r["value"], -r["age"]))  # (the best known first)
    return dict(free_agents=fas, retire=retire, committed=committed)


# the deadline watch's roles: a buyer's weakest one is its need, and a player on the block fits the buyers needing his
ROLE_NAMES = {"C": "a catcher", "1B": "a first baseman", "2B": "a second baseman", "3B": "a third baseman",
              "SS": "a shortstop", "LF": "a left fielder", "CF": "a center fielder", "RF": "a right fielder",
              "SP": "a starting pitcher", "LSP": "a left-handed starter", "CL": "a closer", "RP": "bullpen help",
              "LRP": "a left-handed reliever"}
ROLE_SHORT = {"SP": "SP", "LSP": "SP (L)", "CL": "CP", "RP": "RP", "LRP": "RP (L)"}
FIELD = {1: "C", 2: "1B", 3: "2B", 4: "3B", 5: "SS", 6: "LF", 7: "CF", 8: "RF"}


SECOND_SPOTS = {11: (6, 7, 8), 12: (2, 3, 4, 5), 13: (2, 3, 4, 5, 6, 7, 8)}
SECOND_WORDS = {11: "the outfield", 12: "the infield", 13: "anywhere on the field"}


def second_code(db, k):
    """his secondary position's code (the save's, else the database's column 6), or None: none (the same as his
    position), or a pitcher (whose second slot is only the other role)"""
    sc = getattr(db, "save_second", {}).get(k)
    if sc is None:
        p = db.players.get(k)
        try:
            sc = int(p.get(6)) if p else None
        except (TypeError, ValueError):
            sc = None
    code = listed_code(db, k)
    if sc is None or code in (0, 10) or sc in (0, 10) or sc == code or not (1 <= sc <= 13) or sc == 10:
        return None
    return sc


def second_spots(db, k):
    """the field positions (2 1B ... 8 RF, 1 C) his secondary position lets him play: () for none"""
    sc = second_code(db, k)
    if sc is None:
        return ()
    spots = SECOND_SPOTS.get(sc, (sc,) if 1 <= sc <= 9 else ())
    return tuple(q for q in spots if q != listed_code(db, k))


def second_label(db, k):
    """ "2B", "IF", "OF", "UT" or "" """
    sc = second_code(db, k)
    return {11: "OF", 12: "IF", 13: "UT"}.get(sc) or {1: "C", 2: "1B", 3: "2B", 4: "3B", 5: "SS", 6: "LF", 7: "CF",
                                                      8: "RF", 9: "DH"}.get(sc, "")


def listed_code(db, k):
    """the position code the game lists him at: the save's (so a player moved in the game, Uribe from short to third,
    is a third baseman) when it has one, else the database's. 0/10 a starter/reliever, 1 C ... 8 RF, 9 DH. (A
    pitcher's throwing hand stays the database's: the save's bit for it is the one that's sometimes off.)"""
    sc = getattr(db, "save_code", {}).get(k)
    if sc is not None and sc in range(0, 11):
        return sc
    p = db.players.get(k)
    return int(p.get(5) or -1) if p else -1


def player_role(db, k, pit=None):
    """(role, hand): "C" ... "RF", or "SP"/"RP" for a pitcher (the database's column 5: 0 a starter, 10 a reliever;
    a player the dynasty made: a starter when he goes 4 innings a game or more), hand "L" or "R" (a pitcher's throwing
    hand, column 4), or (None, None) for a DH or a player it doesn't know."""
    p = db.players.get(k)
    if p:
        code = listed_code(db, k)
        if code in (0, 10):
            return ("SP" if code == 0 else "RP"), ("L" if p.get(4) == "1" else "R")
        return FIELD.get(code), None
    pos = db.save_pos.get(k, "")
    if pos in ("RHP", "LHP"):
        starter = pit is not None and pit.get("g") and pit["outs"] / pit["g"] >= 12
        return ("SP" if starter else "RP"), pos[0]
    return ({"OF": "CF"}.get(pos, pos) or None), None


def player_value(db, k, bat=None, pit=None):
    """0..~1.8: the database's star power, salary and prospect flag (importance), times how he's playing this season
    when there's enough of it (an OPS against .750, an ERA against 4.30)."""
    v = db.importance(k)
    if bat and bat.get("ab", 0) >= 40:
        b = bat
        pa = b["ab"] + b["bb"] + b.get("sf", 0)
        ops = (b["h"] + b["bb"]) / max(pa, 1) + b["tb"] / max(b["ab"], 1)
        v *= min(1.4, max(0.6, ops / 0.75))
    elif pit and pit.get("outs", 0) >= 30:
        era = pit["er"] * 27 / pit["outs"]
        v *= min(1.4, max(0.6, 4.3 / max(era, 1.0)))
    return v


def current_skill(save, db):
    """Every rostered player's importance as he is now, not as the game's 2005 database had him: {key: 0..1.3}, on
    the database's own scale (0.1 + 0.55 x star power + 0.35 x pay + 0.3 x top prospect). Star power is how good he
    is now, as a rank among the league's players, put on the database's star scale (as many 4s, 3s ... as it has):
    a hitter by his hitting ratings in this save (contact and power, against right-handers more) and his numbers
    over this season and the two before it (OPS against the league's); a pitcher by his pitching ratings in this
    save (pitch_score) and his ERA against the league's over those seasons. The numbers count for more the more of
    them there are, up to about two thirds; the ratings the rest. Pay is his contract's now; the prospect flag is
    the save's."""
    ratings = save.get("ratings") or {}
    on = {k for ks in save["rosters"].values() for k in ks}
    if not on:
        return {}
    games = save.get("games") or []
    year = day(min(g["day"] for g in games)).year if games else None
    if year is None:
        return {}
    norms = archived_norms(save, db)
    big = len(db.franchises)
    bat, pit = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
    for k in on:
        for r in save["history"].get(k, []):
            if r["year"] < year - 2 or r["team"] >= big or not r["stats"]:
                continue
            w_ = {year: 1.0, year - 1: 0.8, year - 2: 0.5}.get(r["year"], 0)
            lgi = int(db.teams.get(db.franchises[r["team"]], {}).get(4, 0))
            nm_ = norms.get((r["year"], lgi))
            st = r["stats"]
            if r["batter"] and st.get("ab") and st.get("tb"):
                pa = st["ab"] + st.get("bb", 0) + st.get("sf", 0)
                bat[k].update({"pa": pa * w_, "on": (st["h"] + st.get("bb", 0)) * w_, "tb": st["tb"] * w_,
                               "ab": st["ab"] * w_})
                if nm_:
                    bat[k].update({"lob": nm_["obp"] * pa * w_, "lsl": nm_["slg"] * st["ab"] * w_})
            elif not r["batter"] and st.get("outs"):
                pit[k].update({"outs": st["outs"] * w_, "er": st["er"] * w_})
                if nm_:
                    pit[k].update({"ler": nm_["era"] * st["outs"] / 27 * w_})

    def pct(vals):  # {key: value} -> {key: 0..1 rank}
        order = sorted(vals, key=vals.get)
        n = max(1, len(order) - 1)
        return {k: i / n for i, k in enumerate(order)}

    def code(k):
        return listed_code(db, k)
    hitters = [k for k in on if code(k) not in (0, 10) and k in ratings]
    pitchers = [k for k in on if code(k) in (0, 10)]
    rate = {k: 0.3 * (ratings[k][0] + ratings[k][1]) / 2 + 0.7 * (ratings[k][2] + ratings[k][3]) / 2 for k in hitters}
    r_pct = pct(rate)
    perf_h = {k: ((b["on"] / b["pa"]) / (b["lob"] / b["pa"]) + (b["tb"] / b["ab"]) / (b["lsl"] / b["ab"]) - 1)
              for k, b in bat.items() if k in rate and b.get("pa", 0) >= 60 and b.get("lob") and b.get("lsl")}
    p_pct_h = pct(perf_h)
    perf_p = {k: p_["ler"] / max(p_["er"], 0.5) for k, p_ in pit.items() if k in pitchers and p_.get("outs", 0) >= 45
              and p_.get("ler")}
    p_pct_p = pct(perf_p)
    num = lambda v: int(v) if str(v).lstrip("-").isdigit() else 0
    star_db = {k: num((db.players.get(k) or {}).get(42)) for k in pitchers}
    pr = save.get("pitch_ratings") or {}
    if sum(1 for k in pitchers if k in pr) >= 0.8 * max(1, len(pitchers)):  # (his stuff now, from the save)
        s_pct_p = pct({k: (pitch_score(pr[k]) if k in pr else 50) + 0.001 * i for i, k in enumerate(sorted(pitchers))})
    else:  # (an older reader: the database's star power)
        s_pct_p = pct({k: star_db[k] + 0.001 * i for i, k in enumerate(sorted(pitchers))})
    # (a rank put on the database's star scale: as many 4s, 3s ... as the database has, hitters and pitchers apart)
    def scale(group):
        clubs_ = set(db.franchises)  # (the database's own big-leaguers: the players League News ranks are those)
        vals = sorted(num(p.get(42)) for k_, p in db.players.items()
                      if (p.get(5) in ("0", "10")) == (group == "p") and db.team_of.get(k_) in clubs_)
        if not vals:
            return lambda q: q * 4
        return lambda q: vals[min(len(vals) - 1, int(q * (len(vals) - 1) + 0.5))] * 0.7 + q * 4 * 0.3
    sh, sp_ = scale("h"), scale("p")
    out = {}
    pros = save.get("prospects") or {}
    pays = save.get("contracts") or {}
    for k in hitters + pitchers:
        if k in rate:
            pa = bat[k].get("pa", 0) if k in bat else 0
            w_ = min(0.65, pa / 900) if k in p_pct_h else 0  # (the numbers count for more with more of them)
            q = (1 - w_) * r_pct[k] + w_ * p_pct_h.get(k, 0)
            star = sh(q)
        else:
            outs = pit[k].get("outs", 0) if k in pit else 0
            w_ = min(0.65, outs / 600) if k in p_pct_p else 0
            q = (1 - w_) * s_pct_p.get(k, 0) + w_ * p_pct_p.get(k, 0)
            star = sp_(q)
        pay = pays.get(k, (db.salary(k), 0))[0]
        prospect = pros.get(k, num((db.players.get(k) or {}).get(43)))
        out[k] = 0.1 + 0.55 * star / 4 + 0.35 * min(pay / 15_000_000, 1) + 0.3 * (1 if prospect else 0)
    return out


def club_needs(save, db, stats):
    """Every club's strength at each role and its needs: dict(info {key: (role, hand, value, saves)}, strength {team:
    {role: value}}, avg {role: the league's}, roster_of {team: keys}, needs (team -> [roles, the most needed first])).
    A club's needs: its best player at each spot (C ... RF, a closer, the top five starters, the top four other
    relievers, a lefty in the pen) against the league's average there, the furthest below first."""
    teams = db.franchises
    stats = stats or {"bat": {}, "pit": {}}
    # every club's strength at each role
    roster_of = {t: save["rosters"].get(i, []) for i, t in enumerate(teams)}
    info = {}
    strength = {}
    for t, keys in roster_of.items():
        spots = collections.defaultdict(list)
        for k in keys:
            pit, bat = stats["pit"].get(k), stats["bat"].get(k)
            role, hand = player_role(db, k, pit)
            if not role:
                continue
            val = player_value(db, k, bat, pit)
            info[k] = (role, hand, val, (pit or {}).get("sv", 0))
            spots[role].append(k)
        sp = sorted(spots["SP"], key=lambda k: -info[k][2])
        pen = sorted(spots["RP"], key=lambda k: (-info[k][3], -info[k][2]))  # the closer: the most saves, then the best
        closer = pen[:1]
        rest = sorted(pen[1:], key=lambda k: -info[k][2])
        st_ = {r: max((info[k][2] for k in spots[r]), default=0) for r in FIELD.values()}
        # (a player whose secondary position covers a spot, when he isn't the starter at his own: there, at 85%)
        best = {r: max(spots[r], key=lambda k: info[k][2]) for r in FIELD.values() if spots[r]}
        for k in keys:
            if k in info and info[k][0] in FIELD.values() and best.get(info[k][0]) != k:
                for q in second_spots(db, k):
                    if q in FIELD:
                        st_[FIELD[q]] = max(st_[FIELD[q]], 0.85 * info[k][2])
        st_["SP"] = sum(info[k][2] for k in sp[:5]) / 5
        st_["LSP"] = 0.4 if sum(1 for k in sp[:5] if info[k][1] == "L") else 0  # (a rotation with no lefty)
        st_["CL"] = info[closer[0]][2] if closer else 0
        st_["RP"] = sum(info[k][2] for k in rest[:4]) / 4
        st_["LRP"] = 0.3 if any(info[k][1] == "L" for k in pen) else 0  # (a pen with no lefty)
        strength[t] = st_
    avg = {r: sum(strength[t][r] for t in teams) / len(teams) for r in strength[teams[0]]}
    # (what's happening on the field, too: a closer with a low ERA and a pile of saves, or a regular hitting well
    # above the league, isn't a need, whatever the ratings say about him)
    pit_all = [x for x in stats["pit"].values() if x.get("outs")]
    bat_all = [x for x in stats["bat"].values() if x.get("ab")]
    lg_era = 27 * sum(x["er"] for x in pit_all) / max(1, sum(x["outs"] for x in pit_all))
    lg_ops = (obp(collections.Counter({q: sum(x.get(q, 0) for x in bat_all) for q in ("ab", "h", "bb", "sf")})) +
              sum(x.get("tb", 0) for x in bat_all) / max(1, sum(x["ab"] for x in bat_all))) if bat_all else 0
    games_ = max((sum(save["records"].get(i, (0, 0))) for i in range(len(teams))), default=0)
    for t, keys in roster_of.items():
        for k in keys:
            if k not in info:
                continue
            role, _, _, sv = info[k]
            p_, b_ = stats["pit"].get(k), stats["bat"].get(k)
            if role == "RP" and sv >= max(5, games_ // 8) and p_ and p_.get("outs") and \
                    27 * p_["er"] / p_["outs"] <= 0.75 * lg_era and sv == max(
                        (info[q][3] for q in keys if q in info), default=0):
                strength[t]["CL"] = max(strength[t]["CL"], avg["CL"])
            elif role in FIELD.values() and b_ and lg_ops and b_.get("ab", 0) >= 2.5 * max(games_, 1) and \
                    obp(b_) + slg(b_) >= 1.08 * lg_ops:
                strength[t][role] = max(strength[t][role], avg[role])

    def needs(t):
        def gap(r):
            if r in ("LSP", "LRP"):  # no lefty: a need, but after a real hole
                return -0.2 if not strength[t][r] else 0
            return (strength[t][r] - avg[r]) / max(avg[r], 0.05)
        return [r for g_, r in sorted((gap(r), r) for r in avg) if g_ < -0.15][:3]
    return dict(info=info, strength=strength, avg=avg, roster_of=roster_of, needs=needs)


def short_season_line(stats, db, k, save=None):
    """ ".285, 12 HR, 40 RBI" / "8-5, 3.45 ERA" / "21 SV, 2.80 ERA": his line this season (a handful of at-bats or
    innings: none); else this season's in the minors (".301, 9 HR, 27 RBI at Omaha (AAA)"), else last season's
    ("2006: ..."), or "" """
    stats = stats or {"bat": {}, "pit": {}}
    out = _short(db, k, stats["pit"].get(k), stats["bat"].get(k))
    if out or not save or not stats.get("year"):
        return out
    big = len(db.franchises)
    rows = save.get("history", {}).get(k, [])
    for year, farm in ((stats["year"], True), (stats["year"] - 1, False)):
        mine = [r for r in rows if r["year"] == year and r["stats"] and (r["team"] >= big) == farm]
        if not mine:
            continue
        b, p = collections.Counter(), collections.Counter()
        for r in mine:
            (b if r["batter"] else p).update(r["stats"])
        line = _short(db, k, p, b)
        if line:
            t = db.team_at(max(mine, key=lambda r: sum(r["stats"].values()))["team"]) if farm else None
            return f"{line} at {db.farm(t)}" if farm and t else f"{line} in the minors" if farm else f"{year}: {line}"
    return ""


def _short(db, k, pit, bat):
    if pit and pit.get("outs", 0) >= 15 and player_role(db, k, pit)[0] in ("SP", "RP"):
        era = 27 * pit["er"] / pit["outs"]
        return f"{pit['sv']} SV, {era:.2f} ERA" if pit.get("sv", 0) >= 5 else \
            f"{pit['w']}-{pit['l']}, {era:.2f} ERA" if pit.get("gs") or pit["outs"] >= 12 * max(pit.get("g", 1), 1) else \
            f"{era:.2f} ERA in {pit.get('g', 0)} games"
    if bat and bat.get("ab", 0) >= 15:
        return f"{rate3(bat['h'] / bat['ab'])}, {bat['hr']} HR, {bat['rbi']} RBI"
    return ""


def deadline_watch(save, db, today, rec, leader_gb, wildcard, runs, team_of, stories, next_day=None):
    """The trade deadline watch, from mid-June to a week past the deadline (None otherwise): dict(deadline (a date),
    days (to go: 0 the day itself, below 0 past it), buyers [dict(team, w, l, gb, needs [roles, the most needed
    first])], sellers [dict(team, w, l, gb, chip (their best player on their trading block))], block [dict(player,
    team, age, pay, years, role, hand, fits)]: the clubs' trading blocks, the game's, deals [stories]). Buyers are within reach of a playoff spot, sellers out of it, as
    the games left allow. A club's needs: its best player at each spot (C ... RF, a closer, the top five starters,
    the top four other relievers, a lefty in the pen) against the league's average there, the furthest below first.
    The block is every club's trading block as the game keeps it (_trade_blocks), the best first, each player with
    the buyers needing his role. A short season's break (no games from May to the All-Star Game and the second half's start, late July
    in a 64-game one) counts from its next game day."""
    if not today:
        return None
    now = day(today)
    if not save.get("trade_deadline", True):  # (the dynasty's Trade Deadline setting off: no deadline to watch)
        return None
    start = datetime.date(now.year, *DEADLINE_FROM)
    if now < start and next_day and day(next_day) >= start:
        now = day(next_day)
    # (the day's trades and moves are in the save before its games are: it's that day already)
    done = max((e_["day"] for e_ in save["trades"] + save["moves"]
                if today < e_["day"] <= (newest_date(save) or today)), default=None)
    if done and day(done) > now:
        now = day(done)
    deadline = datetime.date(now.year, *DEADLINE)
    if now < start or (now - deadline).days > DEADLINE_WRAP_DAYS:
        return None
    teams = db.franchises
    stats = season_stats(save, db) or {"bat": {}, "pit": {}}
    left = collections.Counter()
    for g in save["games"]:
        if not g["played"]:
            left[g["home"]] += 1
            left[g["away"]] += 1

    def gb(t):
        return min(leader_gb.get(t, 99), min((r.get("wcgb", 99) for lg in wildcard.values() for r in lg
                                              if r["team"] == t), default=99))

    cn = club_needs(save, db, stats)
    info, strength, avg, roster_of, needs = cn["info"], cn["strength"], cn["avg"], cn["roster_of"], cn["needs"]

    buyers, sellers = [], []
    for t in teams:
        g_, n = gb(t), left[t]
        wc = min((r.get("wcgb", 99) for lg in wildcard.values() for r in lg if r["team"] == t), default=99)
        dv = leader_gb.get(t, 99)
        # where he stands: "AL East Leader", "Wild Card Leader", or games back of the nearer of the two
        spot = race_spot(t, db, leader_gb, wildcard)
        row = dict(team=t, w=rec[t][0], l=rec[t][1], gb=g_, spot=spot)
        if g_ <= max(4, 0.12 * n):
            row["needs"] = needs(t)
            buyers.append(row)
        elif g_ >= max(6, 0.2 * n):
            sellers.append(row)
    buyers.sort(key=lambda r: (r["gb"], -r["w"]))
    sellers.sort(key=lambda r: (-r["gb"], r["w"]))
    buyers, sellers = buyers[:10], sellers[:8]  # (the block's fits are from the buyers shown)

    def fits_for(role, hand, k=None):
        want = {role}
        if k is not None:  # (and the spots his secondary position covers)
            want |= {FIELD[q] for q in second_spots(db, k) if q in FIELD}
        if role == "SP":
            want |= {"LSP"} if hand == "L" else set()
        if role == "RP":
            want |= {"CL"} | ({"LRP"} if hand == "L" else set())
        return [b["team"] for b in buyers if want & set(b["needs"])][:3]

    # the trading blocks, the game's (each club's, up to three players): the best first, with the buyers needing
    # each one's role (not his own club)
    block = []
    for i, keys in save.get("blocks", {}).items():
        t = teams[i]
        for k in keys:
            pit, bat = stats["pit"].get(k), stats["bat"].get(k)
            role, hand, val, sv = info.get(k) or (*player_role(db, k, pit), player_value(db, k, bat, pit),
                                                    (pit or {}).get("sv", 0))
            if not role:
                role = db.pos(k) or "DH"
            pay, years = save.get("contracts", {}).get(k, (db.salary(k), 0))
            if role == "RP" and sv and sv == max((info[x][3] for x in roster_of[t] if x in info), default=0):
                role = "CL"
            block.append(dict(player=k, team=t, age=db.age(k, now) or 0, pay=pay, years=years, role=role, hand=hand,
                              line=short_season_line(stats, db, k, save),
                              fits=[f for f in fits_for("RP" if role == "CL" else role, hand, k) if f != t],
                              score=val))
    block.sort(key=lambda b: -b["score"])
    block_all = list(block)
    block = block[:15]
    # conjecture, apart from the blocks: the sellers' veterans and expiring contracts their clubs haven't put on the
    # block (yet), the likeliest first
    on_block = {b["player"] for b in block} | {k for keys in save.get("blocks", {}).values() for k in keys}
    could = []
    in_race = {b["team"] for b in buyers}
    seller_teams = {r["team"] for r in sellers}
    losing = [t for t in teams if t not in in_race and rec[t][0] < rec[t][1]]  # (the sellers, and losing clubs on the fence)
    for t in losing:
        for k in roster_of[t]:
            if k in on_block or k not in info:
                continue
            role, hand, val, sv = info[k]
            pay, years = save.get("contracts", {}).get(k, (db.salary(k), 0))
            age = db.age(k, now) or 0
            fa = expiring_trade_candidate(save, db, k, years)  # (a young player's "expiring" deal: his club controls him)
            if val < 0.35 or not (fa or age >= 31) or (years >= 3 and age < 30):
                continue
            if role == "RP" and sv and sv == max((info[x][3] for x in roster_of[t] if x in info), default=0):
                role = "CL"
            could.append(dict(player=k, team=t, age=age, pay=pay, years=years, role=role, hand=hand,
                              line=short_season_line(stats, db, k, save),
                              fits=fits_for("RP" if role == "CL" else role, hand, k),
                              score=val * (1.5 if fa else 1.0) * (1.2 if age >= 31 else 1.0) *
                              (1.5 if t in seller_teams else 1.0)))  # (a club out of it sells first)
    could.sort(key=lambda b: -b["score"])
    # each seller's top chip: its best player another club would want, from its trading block or its veterans and
    # expiring deals (a player the game put on the block but no contender would trade for isn't a chip)
    for r in sellers:
        cands = [b for b in block_all if b["team"] == r["team"] and b["score"] >= 0.45] + \
                [b for b in could if b["team"] == r["team"]]
        best_ = max(cands, key=lambda b: info[b["player"]][2] if b["player"] in info else b["score"], default=None)
        r["chip"] = best_["player"] if best_ else None
    per = collections.Counter()
    picked = []
    for b in could:  # (two a club at most)
        if per[b["team"]] < 2:
            picked.append(b)
            per[b["team"]] += 1
    could = picked[:5]
    since = (datetime.date(now.year, *DEADLINE_FROM) - DAY0).days + 1
    clubs = set(teams)
    deals = [s_ for s_ in stories if s_["kind"] == "Trade" and s_["day"] >= since
             and any(t in clubs for t in s_["raw_teams"])]  # (the big-league clubs' deals, not the farm teams')
    deals.sort(key=lambda s_: -s_["day"])
    for b in block + could:
        b["status"] = contract_status(save, db, b["player"], b["years"])
        b["fa"] = free_agent_to_be(save, db, b["player"], b["years"])
    return dict(deadline=deadline, days=(deadline - now).days, buyers=buyers, sellers=sellers, block=block, could=could,
                deals=deals)


def build(save, db):
    """Everything the page shows: standings, scores, matchups and ranked headlines."""
    mark_doubleheaders(save)
    db.bind(save)
    db.save_pos = save.get("positions") or {}
    db.save_code = save.get("pos_codes") or {}
    db.save_second = save.get("sec_codes") or {}
    db.current = {}
    try:
        db.current = current_skill(save, db)
    except Exception:  # (the database's own values, rather than no paper)
        db.current = {}
    db.save_born = save.get("born") or {}
    teams = db.franchises
    if len(teams) != 30:
        raise NewsError("the game's database doesn't have the 30 franchises")
    # the All-Star Game (the AL All-Stars and the NL All-Stars, teams of no club) is in the schedule from the
    # All-Star break: an exhibition, out of the standings, the scores and the matchups
    clubs = set(teams)
    # the trades and moves the save keeps from last season carry this season's year: one dated after today is last
    # year's (the same month and day)
    newest = newest_date(save)
    if newest is not None:
        for ev in list(save["trades"]) + list(save["moves"]):
            if ev["day"] > newest:
                d = day(ev["day"])
                try:
                    ev["day"] = (d.replace(year=d.year - 1) - DAY0).days + 1
                except ValueError:  # (February 29th)
                    ev["day"] = (d.replace(year=d.year - 1, day=28) - DAY0).days + 1
    all_star = [g for g in save["games"] if g["home"] not in clubs or g["away"] not in clubs]
    save["games"] = [g for g in save["games"] if g["home"] in clubs and g["away"] in clubs]
    rec = {t: save["records"][i] for i, t in enumerate(teams)}
    played = sorted((g for g in save["games"] if g["played"]), key=lambda g: g["day"])
    upcoming = sorted((g for g in save["games"] if not g["played"]), key=lambda g: g["day"])
    last_day = played[-1]["day"] if played else None
    season_end = max((g["day"] for g in save["games"]), default=None)
    next_day = upcoming[0]["day"] if upcoming else None
    today = last_day or next_day or 0

    # per team: results in order, runs for and against, home and road
    form = collections.defaultdict(list)
    runs = collections.defaultdict(lambda: [0, 0])
    split = collections.defaultdict(lambda: [0, 0, 0, 0])
    for g in played:
        for me, them, mr, tr, home in ((g["away"], g["home"], g["ar"], g["hr"], False),
                                       (g["home"], g["away"], g["hr"], g["ar"], True)):
            w = mr > tr
            form[me].append("W" if w else "L")
            runs[me][0] += mr
            runs[me][1] += tr
            split[me][(0 if home else 2) + (0 if w else 1)] += 1

    def streak(t):
        f = form.get(t, [])
        if not f:
            return ""
        k = 1
        while k < len(f) and f[-1 - k] == f[-1]:
            k += 1
        return f"{f[-1]}{k}"

    def pct(t):
        w, l = rec[t]
        return w / (w + l) if w + l else 0.0

    divisions = []
    leader_gb = {}
    for dv in range(6):
        members = sorted((t for t in teams if int(db.teams[t].get(5, -1)) == dv), key=lambda t: (-pct(t), -rec[t][0]))
        top = members[0]
        rows = []
        for t in members:
            gb = ((rec[top][0] - rec[t][0]) + (rec[t][1] - rec[top][1])) / 2
            leader_gb[t] = gb
            last10 = form.get(t, [])[-10:]
            rows.append(dict(team=t, w=rec[t][0], l=rec[t][1], pct=pct(t), gb=gb, streak=streak(t),
                             last10=f"{last10.count('W')}-{last10.count('L')}", rs=runs[t][0], ra=runs[t][1],
                             home="%d-%d" % tuple(split[t][:2]), road="%d-%d" % tuple(split[t][2:])))
        divisions.append(dict(name=DIVISIONS[dv], rows=rows))

    # the wild card: the best non-leader in each league
    wildcard = {}
    for lg in (0, 1):
        leaders = {d["rows"][0]["team"] for d in divisions[3 * lg:3 * lg + 3]}
        rest = sorted((r for d in divisions[3 * lg:3 * lg + 3] for r in d["rows"] if r["team"] not in leaders),
                      key=lambda r: (-r["pct"], -r["w"]))
        if rest:
            best = rest[0]
            for r in rest:
                r["wcgb"] = ((best["w"] - r["w"]) + (r["l"] - best["l"])) / 2
            wildcard[lg] = rest

    games_played = max((sum(rec[t]) for t in teams), default=0)
    postseason = in_postseason(save)
    sched_len, _ = season_schedule(save, db)
    season_len = max(sched_len.values()) if sched_len else 162  # (64 in a 64-game season, not 162)
    odds, magic, elim = {}, {}, {}
    if not postseason and games_played >= 0.15 * season_len:  # (the races: odds a sixth of the way in on)
        odds = playoff_odds(save, db, rec, runs, divisions)
        magic, elim = magic_numbers(rec, divisions, sched_len or {})
        for d in divisions:
            for r in d["rows"]:
                if r["team"] in odds:
                    r["odds"] = odds[r["team"]]
                r["magic"] = magic.get(r["team"])
                r["elim"] = elim.get(r["team"])
    series_all = playoffs(save, db) if postseason else []
    in_playoffs = {t for sr in series_all for t in (sr["top"], sr["other"])}

    def contention(t):
        """1.0 for a team out of it, up to 1.5 for one in the thick of a race."""
        t = db.org_of.get(t, t)
        if t not in rec:
            return 0.8
        left = max(season_len - sum(rec[t]), 10) if games_played else season_len
        gb = min(leader_gb.get(t, 99), min((r.get("wcgb", 99) for lg in wildcard.values() for r in lg
                                            if r["team"] == t), default=99))
        close = max(0.0, 1 - gb / max(left * 0.15, 3))
        return 1.0 + 0.5 * close

    def mine(*ts):
        return save["user"] is not None and any(db.org_of.get(t, t) == save["user"] for t in ts)

    def fade(d):  # (never below a tenth: last month's blockbuster still beats this week's call-up of a nobody)
        return max(0.1, math.exp(-max(0, today - d) / WEIGHTS["fade_days"]))

    names = save["names"]

    def who(k, with_pos=True):
        """ "RHP Vicente Padilla" (the save's name for him, the database's position)"""
        n = names.get(k) or db.name(k) or "an unnamed player"
        p = db.pos(k) if with_pos else ""
        return f"{p} {n}" if p else n

    def last(k):
        n = names.get(k) or db.name(k) or "?"
        return surname(n)

    def listed(keys):
        w = [who(k) for k in keys]
        return w[0] if len(w) == 1 else ", ".join(w[:-1]) + " and " + w[-1] if w else "nobody"

    # where each player is now: a big-league roster in the save, else a team's roster block (a farm team's, or the
    # disabled list's), else the last trade or move, else 2005's team
    team_of = _teams_of_players(save, db)
    for k, i in save.get("placed", {}).items():
        t = teams[i] if i < len(teams) else db.team_at(i)
        if t:
            team_of[k] = t
    for i, keys in save["rosters"].items():
        for k in keys:
            team_of[k] = teams[i]

    stories = []

    def add(score, kind, head, body, d, teams_, players=(), sub=None):
        mult = WEIGHTS["your_team"] if mine(*teams_) else 1.0
        stories.append(dict(score=score * mult * fade(d), kind=kind, sub=sub or kind, head=head, body=body, day=d,
                            raw_teams=list(teams_),
                            teams=[db.org_of.get(t, t) for t in teams_], players=list(players), mine=mine(*teams_)))

    # (an older save loaded: nothing the ledger saw after its day)
    clubs_log = {ci: [e for e in ent if newest is None or e["day"] <= newest] for ci, ent in
                 ((save.get("ledger") or {}).get("clubs_log") or {}).items()}

    def on_block_since(ci, k, d):
        """the day player k went on club ci's trading block, if he was on it in the run before day d (the ledger's
        club history: the first entry of his last unbroken stretch on it), else None: also None when he was on it
        already the first time League News looked (when he went on it isn't known)"""
        ent = [e for e in clubs_log.get(ci, []) if e["day"] < d]
        if not ent or k not in (ent[-1].get("block") or []):
            return None
        j = len(ent) - 1
        while j > 0 and k in (ent[j - 1].get("block") or []):
            j -= 1
        return ent[j]["day"] if j > 0 else None

    # (the dynasty's past, from League News' own archive: callbacks in this season's stories)
    arch = {int(y): v for y, v in ((save.get("ledger") or {}).get("seasons") or {}).items()}

    def this_year_():  # (stats comes later on: looked up when a callback's made)
        return (stats or {}).get("year")

    def past_years_():
        return sorted(y for y in arch if this_year_() and y < this_year_())

    def div_won(y, t):
        st = arch.get(y, {}).get("standings") or {}
        me = st.get(str(t))
        if not me:
            return None  # (not known)
        return all(me[0] >= r[0] for r in st.values() if r[2] == me[2])

    def title_note(t):
        """ "It's their third straight AL Central title." / "Their first since 2008." / "" """
        this_year, past_years = this_year_(), past_years_()
        known = [y for y in reversed(past_years) if div_won(y, t) is not None]
        if not known or known[0] != this_year - 1:
            return ""
        run = 0
        for y in known:
            if div_won(y, t) and y == this_year - 1 - run:
                run += 1
            else:
                break
        if run:
            nth = ORD_WORDS[min(run + 1, len(ORD_WORDS) - 1)]
            return _pick(f"{t}{this_year}tn", f" It's their {nth} straight division title.",
                         f" That's {_num(run + 1)} division titles in a row.", f" They've won the division {_num(run + 1)} years running.",
                         f" The division is theirs again, {_num(run + 1)} straight years.",
                         f" Make it {_num(run + 1)} division crowns in a row.", f" No one else has won it since {this_year - run - 1}." if run >= 1 else "")
        last_ = next((y for y in known if div_won(y, t)), None)
        if last_:
            return _pick(f"{t}{this_year}tn", f" It's their first division title since {last_}.",
                         f" Their first since {last_}.", f" They hadn't won it since {last_}.", f" The wait since {last_} is over.",
                         f" It's been a while: their last division title came in {last_}.",
                         f" Back on top for the first time since {last_}.")
        if len(known) >= 2 and known == list(range(this_year - 1, this_year - 1 - len(known), -1)):
            return f" It's their first division title in the {len(known) + 1} seasons League News has kept."
        return ""

    def award_note(k, prize):
        """ "It's his second MVP (also 2008)." """
        won = [y for y in past_years_() for lg_ in (arch[y].get("awards") or {}).values()
               if lg_.get(prize) and lg_[prize][0] == k]
        if not won:
            return ""
        what = {"MVP": "MVP", "Cy Young": "Cy Young", "Rookie": "Rookie of the Year"}[prize]
        n_ = len(won) + 1
        return f" It's his {ORD_WORDS[min(n_, len(ORD_WORDS) - 1)]} {what} ({', '.join(map(str, won))})."

    def october_note(w, round_):
        """the winner's history, from the archive: for a World Series, its titles before ("Their second title in
        three years.", "Their first since 2006."); for a pennant, its World Series trips ("Back in the World Series
        for the first time since 2008.", "Their second straight pennant.")"""
        this_year, past = this_year_(), past_years_()
        if not past:
            return ""
        if round_ == 2:
            won = [y for y in past if arch[y].get("champion") == w]
            lost = [y for y in past if arch[y].get("runner_up") == w]
            sd = f"{w}{this_year}cn"
            if won and won[-1] == this_year - 1:
                run = 1
                while this_year - 1 - run in won:
                    run += 1
                nth = ORD_WORDS[min(run + 1, len(ORD_WORDS) - 1)]
                return _pick(sd, f" It's their {nth} straight title.", f" That's {_num(run + 1)} titles in a row.",
                             f" They've won it {_num(run + 1)} years running.", f" The champions repeat: {_num(run + 1)} straight titles.",
                             f" Nobody can knock them off: {_num(run + 1)} titles in a row.",
                             f" It's a dynasty within the dynasty, {_num(run + 1)} straight.")
            if won:
                n_ = len(won) + 1
                recent = [y for y in won if y >= this_year - 4]
                if len(recent) >= 1:
                    m_ = len(recent) + 1
                    return _pick(sd, f" It's their {ORD_WORDS[min(m_, len(ORD_WORDS) - 1)]} title in "
                                     f"{_num(this_year - recent[0] + 1)} years (also {', '.join(map(str, recent))}).",
                                 f" They also won it in {', '.join(map(str, won[-3:]))}." if n_ <= 4 else
                                 f" It's title number {n_} for them.",
                                 f" The trophy case is getting full: {_num(n_)} titles now." if n_ >= 3 else
                                 f" A second title for them, after {won[-1]}.",
                                 f" It's their {ORD_WORDS[min(n_, len(ORD_WORDS) - 1)]} championship.",
                                 f" The {this_year} title is number {n_} for them.")
                return _pick(sd, f" It's their first title since {won[-1]}.",
                             f" Their first championship since {won[-1]}.", f" They hadn't won it all since {won[-1]}.",
                             f" The last one came in {won[-1]}.", f" The last time they won it was {won[-1]}.",
                             f" Champions again, for the first time since {won[-1]}.")
            if lost and lost[-1] >= this_year - 4:
                return _pick(sd, f" They lost the World Series in {lost[-1]}; this time they finished the job.",
                             f" A year after falling short in {lost[-1]}, they won it all." if lost[-1] == this_year - 1
                             else f" They came up short in the {lost[-1]} World Series. Not this time.",
                             f" The {lost[-1]} World Series got away from them; this one didn't.",
                             f" After losing in the {lost[-1]} World Series, they're on top.",
                             f" Close in {lost[-1]}, champions now.", f" This time, they didn't let it slip.")
            if len(past) >= 3:
                return f" It's the first title for the {db.club(w)} in the {len(past) + 1} seasons League News has kept."
            return ""
        if round_ == 1:
            trips = [y for y in past for x in arch[y].get("postseason") or []
                     if x["name"] == "World Series" and w in (x["top"], x["other"])]
            sd = f"{w}{this_year}pn"
            if trips and trips[-1] == this_year - 1:
                run = 1
                while this_year - 1 - run in trips:
                    run += 1
                return _pick(sd, f" It's their {ORD_WORDS[min(run + 1, len(ORD_WORDS) - 1)]} straight pennant.",
                             f" They're going back to the World Series for the {ORD_WORDS[min(run + 1, len(ORD_WORDS) - 1)]} "
                             "year in a row.",
                             f" That's {_num(run + 1)} pennants in a row.", f" The pennant is theirs again.",
                             f" Another October, another pennant: {_num(run + 1)} straight.", f" The league is theirs again.")
            if trips:
                return _pick(sd, f" They're back in the World Series for the first time since {trips[-1]}.",
                             f" It's their first pennant since {trips[-1]}.",
                             f" They hadn't won a pennant since {trips[-1]}.", f" Their last trip came in {trips[-1]}.",
                             f" It had been a while: their last pennant was in {trips[-1]}.", f" Back in the Fall Classic, for the first time since {trips[-1]}.")
            if len(past) >= 3:
                return _pick(sd, f" It's their first trip to the World Series in the {len(past) + 1} seasons "
                                 "League News has kept.", " It's their first pennant of the dynasty.", " It's their first pennant since League News started keeping track.",
                                 " It's their first World Series of the dynasty.")
        return ""

    def rematch_note(a_, b_, name):
        """ "A rematch of the 2008 ALCS, won by the Royals." """
        for y in reversed(past_years_()):
            for x in arch[y].get("postseason") or []:
                if {x["top"], x["other"]} == {a_, b_} and x.get("winner"):
                    return _pick(f"{a_}{b_}{y}rm", f" It was a rematch of the {y} {x['name']}, won by the "
                                 f"{db.club(x['winner'])}.", f" The two met in the {y} {x['name']} too; the "
                                 f"{db.club(x['winner'])} won that one.",
                                 f" They'd met in the {y} {x['name']}, and the {db.club(x['winner'])} won it.",
                                 f" These two have done this before: the {y} {x['name']}, to the {db.club(x['winner'])}.",
                                 f" Memories of the {y} {x['name']}, which went to the {db.club(x['winner'])}.",
                                 f" The {y} {x['name']} was theirs too, and the {db.club(x['winner'])} won it.",
                                 f" Last time they met this late, in the {y} {x['name']}, the {db.club(x['winner'])} won.")
        return ""

    words = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}
    for tr in save["trades"]:
        a, b = tr["sides"]  # each side: a team and the players it gave up
        big = a["team"] in rec and b["team"] in rec
        imp_a = sum(db.importance(k) for k in a["players"])
        imp_b = sum(db.importance(k) for k in b["players"])
        size = WEIGHTS["trade"] if a["team"] in rec or b["team"] in rec else WEIGHTS["trade_minors"]
        score = size * (imp_a + imp_b) * max(contention(a["team"]), contention(b["team"]))
        # told from the side of the team that got the biggest name
        give, get = (a, b) if imp_a >= imp_b else (b, a)
        star = max(give["players"], key=db.importance, default=None)
        n = len(a["players"]) + len(b["players"])
        lop = abs(imp_a - imp_b) > 0.6
        buyer, seller = get["team"], give["team"]
        st_ = f"{tr['day']}{star}tr"
        P = lambda tag, *o: _pick(st_ + tag, *o)
        if star is None:
            head = f"{db.city(buyer)} and {db.city(seller)} make a deal"
        elif lop:
            head = P("h", f"{db.club(buyer)} land {last(star)} from {db.city(seller)}",
                     f"{db.club(buyer)} acquire {last(star)}", f"{last(star)} dealt to {db.club(buyer)}",
                     f"{db.club(seller)} send {last(star)} to {db.city(buyer)}", f"{last(star)} heads to {db.city(buyer)}",
                     f"{db.club(buyer)} trade for {last(star)}", f"{db.club(buyer)} bring in {last(star)}")
        elif n > 2:
            stars = sorted(give["players"] + get["players"], key=db.importance, reverse=True)[:2]
            head = P("h", f"{last(stars[0])}, {last(stars[1])} in {words.get(n, str(n))}-player deal",
                     f"{words.get(n, str(n)).capitalize()}-player trade sends {last(stars[0])} to "
                     f"{db.club(buyer if stars[0] in give['players'] else seller)}",
                     f"{db.club(buyer)}, {db.club(seller)} swap {words.get(n, str(n))} players",
                     f"{db.club(buyer)} and {db.club(seller)} make {words.get(n, str(n))}-player trade",
                     f"{last(stars[0])} headlines {words.get(n, str(n))}-player swap",
                     f"Big swap: {last(stars[0])} and {last(stars[1])} change teams")
        else:
            other = last(get['players'][0]) if get['players'] else ''
            head = P("h", f"{db.club(buyer)} trade {other} for {last(star)}",
                     f"{db.club(buyer)} get {last(star)}, give up {other}" if other else
                     f"{db.club(buyer)} get {last(star)}",
                     f"{last(star)} for {other}: {db.club(buyer)}, {db.club(seller)} swap" if other else
                     f"{db.club(buyer)} pick up {last(star)}",
                     f"{db.club(seller)} deal {last(star)} to {db.city(buyer)}", f"{last(star)} traded to {db.club(buyer)}",
                     f"{db.club(buyer)} add {last(star)} in trade")
        body = P("b", f"{db.named(buyer)[0].upper()}{db.named(buyer)[1:]} acquired {listed(give['players'])} from "
                      f"{db.named(seller)} for {listed(get['players'])}.",
                 f"{db.named(buyer)[0].upper()}{db.named(buyer)[1:]} got {listed(give['players'])} from "
                 f"{db.named(seller)}, sending back {listed(get['players'])}.",
                 f"{db.named(seller)[0].upper()}{db.named(seller)[1:]} traded {listed(give['players'])} to "
                 f"{db.named(buyer)} for {listed(get['players'])}.",
                 f"In a trade with {db.named(seller)}, {db.named(buyer)} added {listed(give['players'])} and gave up "
                 f"{listed(get['players'])}.",
                 f"{listed(give['players'])} {'is' if len(give['players']) == 1 else 'are'} headed to {db.named(buyer)}, "
                 f"with {listed(get['players'])} going to {db.named(seller)}.",
                 f"{db.named(buyer)[0].upper()}{db.named(buyer)[1:]} and {db.named(seller)} made a trade: "
                 f"{listed(give['players'])} for {listed(get['players'])}.")
        if big and lop:
            body += P("x", f" A big pickup for {db.city(buyer)}.", f" It's a significant addition for "
                      f"{db.city(buyer)}.", f" {db.city(buyer)} lands the biggest name in the deal.", f" {db.city(buyer)} gets the best player in it.",
                      f" It's a coup for {db.city(buyer)}.", f" {db.city(buyer)} comes out of it with the prize.")
        for side in (a, b):  # (a player in it who'd been on his club's trading block: since when)
            since_ = None
            if side["team"] in db.franchises:
                ci = str(db.franchises.index(side["team"]))
                for p_ in side["players"]:
                    since_ = on_block_since(ci, p_, tr["day"])
                    if since_:
                        body += block_trade_line(P, dict(club=db.club(side["team"]), last=last(p_), since=since_))
                        break
            if since_:
                break
        add(score, "Trade", head.replace("  ", " "), body, tr["day"], [a["team"], b["team"]],
            a["players"] + b["players"])
        stories[-1]["trade"] = tr

    NEW = object()

    trips = []  # (each trip to a disabled list: the ledger's, and the ones in the save now)
    for ks, tl in ((save.get("ledger") or {}).get("il") or {}).items():
        trips += [dict(t_, player=int(ks)) for t_ in tl]
    known_ = {(t_["player"], t_["placed"]) for t_ in trips}
    kinds_ = {h["player"]: h.get("kind") for h in save.get("hurt", [])}
    for k_, (i_, placed_, length_) in save.get("listed", {}).items():
        if (k_, placed_) not in known_:
            trips.append(dict(player=k_, club=i_, placed=placed_, length=length_, kind=kinds_.get(k_), seen=None,
                              off=None))

    def P_hist(k):
        return lambda tag, *o: _pick(f"{k}{today}{tag}ih", *o)

    def il_cause(k, club_i, d, up_):
        """the teammate whose trip to (up_) or from the disabled list the move on day d was for: (key, trip), or None.
        A call-up: one of club club_i's who went on it from 3 days before to the day after (a hitter for a hitter
        first, then the nearest day). A send-down: one seen on it up to that day and off it after, his time up
        within a few days of it (League News sees the lists only when it's run: a return between runs is placed
        then)"""
        pit = db.save_code.get(k) in (0, 10)
        if up_:
            c_ = [t_ for t_ in trips if t_["club"] == club_i and t_["player"] != k and d - 3 <= t_["placed"] <= d + 1
                  and t_.get("kind") != 49]
        else:
            c_ = [t_ for t_ in trips if t_["club"] == club_i and t_["player"] != k and t_.get("off") is not None
                  and (t_.get("seen") or t_["placed"]) <= d <= t_["off"] and
                  d - 5 <= t_["placed"] + t_["length"] <= d + 2]
        if not c_:
            return None
        c_.sort(key=lambda t_: ((db.save_code.get(t_["player"]) in (0, 10)) != pit, abs(t_["placed"] - d)))
        return c_[0]["player"], c_[0]

    def new_closers_and_blocks():
        """from the ledger's club history: a new closer (the last ten days), and a player newly put on a trading block
        (the last ten days, and still on it)"""
        if not today:
            return
        listed_ = save.get("listed", {})
        for ci, ent in clubs_log.items():
            i = int(ci)
            if i >= len(db.franchises) or len(ent) < 2:
                continue
            t = db.franchises[i]
            # the closer
            for j in range(len(ent) - 1, 0, -1):
                if ent[j]["day"] < today - 10:
                    break
                new_, old_ = ent[j]["roles"].get("CP") or [], ent[j - 1]["roles"].get("CP") or []
                if new_ and new_ != old_:
                    k = new_[0]
                    o = old_[0] if old_ else None
                    where = ""
                    if o is not None:
                        role_ = next((r for r, ks in ent[-1]["roles"].items() if o in ks), None)
                        where = {"SU": "setup", "MR": "middle relief", "LR": "long relief", "SP": "the rotation"}.get(role_) \
                            or ("the disabled list" if o in listed_ else "gone" if o not in save["rosters"].get(i, []) else "")
                    line, _ = form_text(stats["pit"].get(k), True)
                    oline, ohow = form_text(stats["pit"].get(o), True) if o else ("", "")
                    Pc = lambda tag, *opts, _k=k, _d=ent[j]["day"]: _pick(f"{_k}{_d}{tag}cl", *opts)
                    head, body = closer_story(Pc, dict(club=db.club(t), full=db.full(t), city=db.city(t), who=who(k),
                                                       last=last(k), old_who=who(o) if o else None,
                                                       old_last=last(o) if o else None, where=where,
                                                       line=line, old_line=oline,
                                                       old_how=ohow))
                    score = 0.9 * (0.6 + db.importance(k)) * (contention(t) if t else 1.0)
                    add(score, "Bullpen", head, body, ent[j]["day"], [t], [k] + ([o] if o else []), "Closer")
                    break
            # the trading block: put on it in the last ten days, still on it now
            now_block = ent[-1].get("block") or []
            for k in now_block:
                since = on_block_since(ci, k, today + 1)
                if since is None or since < today - 10 or k not in save["rosters"].get(i, []):
                    continue
                if db.importance(k) < 0.4 and not mine(t):  # (a fringe player on the block: no story, but yours)
                    continue
                pit = db.save_code.get(k) in (0, 10)
                line, _ = form_text(stats["pit" if pit else "bat"].get(k), pit)
                Pb = lambda tag, *opts, _k=k, _d=since: _pick(f"{_k}{_d}{tag}tb", *opts)
                md_ = (club_moods(save, playing_time_marks(db.root)).get(i) or (0, {}))[1].get(k)
                why = [] if not md_ or md_["happy"] > 40 else \
                    ["playing time"] * (md_["parts"]["role"] <= 8) + ["contract"] * (md_["parts"]["contract"] <= 10)
                head, body = block_story(Pb, dict(club=db.club(t), full=db.full(t), who=who(k), last=last(k),
                                                  line=line,
                                                  contract=(save.get("contracts") or {}).get(k),
                                                  year=day(today).year, age=db.age(k, day(today)), unhappy=why))
                score = 0.7 * (0.4 + db.importance(k)) * (contention(t) if t else 1.0)
                add(score, "Trade talk", head, body, since, [t], [k], "Trading block")

    def season_left(t, d):
        """the share of club t's schedule still to play after day d (1 before the season)"""
        mine = [g["day"] for g in save["games"] if t in (g["home"], g["away"])]
        return sum(1 for g_ in mine if g_ > d) / len(mine) if mine else 1

    def listed_years(ys):
        return ", ".join(map(str, ys[:-1])) + (" and " if len(ys) > 1 else "") + str(ys[-1])

    def streak_from(ys, now):
        """the first of his big-league seasons running unbroken up to last season, if it's five or more"""
        if not ys or ys[-1] != now - 1:
            return None
        y = ys[-1]
        while y - 1 in ys:
            y -= 1
        return y if now - y >= 5 else None

    def hist_team(k, d, to):
        """where k was before a move to `to` on day d, from his season rows (better than the 2005 rosters years on):
        this season's club, unless that's `to` already (the move made the row), else last season's"""
        rows = [r for r in save.get("history", {}).get(k, []) if r["year"] <= day(d).year]
        now = [db.team_at(r["team"]) for r in rows if r["year"] == day(d).year]
        if any(t_ != to for t_ in now):
            return next(t_ for t_ in reversed(now) if t_ != to)
        older = [r for r in rows if r["year"] < day(d).year]
        if older:
            return db.team_at(max(older, key=lambda r: r["year"])["team"])
        return NEW if now or not db.team_of.get(k) else None  # new to the league: signed (a free agent, a draftee)

    # (this season's numbers, for what the moves' stories say of a player: the same season_stats as below)
    stats = season_stats(save, db)

    def last_season_line(k, yr):
        """his big-league line the season before yr (summed over his clubs), or None"""
        rows = [r for r in save.get("history", {}).get(k, []) if r["year"] == yr - 1 and r["team"] < len(db.franchises)]
        if not rows:
            return None, None
        tot = collections.Counter()
        for r in rows:
            tot.update(r["stats"])
        return tot, not rows[0].get("batter", True)

    seen_on = {}  # where a player was before each move, by date
    for mv in sorted(save["moves"], key=lambda m: m["day"]):
        k, to = mv["player"], mv["team"]
        before = seen_on.get(k) or hist_team(k, mv["day"], to) or db.team_of.get(k)
        seen_on[k] = to
        new = before is NEW
        if new:
            before = None
        up = to in rec
        imp = db.importance(k)
        score = WEIGHTS["callup" if up else "senddown"] * imp * contention(to)
        org = db.org_of.get(to, to)
        same_org = before is not None and db.org_of.get(before, before) == org
        # into another organization with no trade: a signing (how a dynasty moves free agents)
        signed = new or before is not None and not same_org and not any(
            k in sd["players"] for t_ in save["trades"] for sd in t_["sides"] if abs(t_["day"] - mv["day"]) <= 1)
        sm = f"{k}{mv['day']}mv"
        P = lambda tag, *o: _pick(sm + tag, *o)
        # (his big-league seasons before this one, his age, and whether he's a top prospect or a young star: for the
        # call-ups and send-downs worth more than a line)
        yr_now = day(mv["day"]).year + (0 if day(mv["day"]).month >= 4 else -1)
        mlb_years = sorted({r["year"] for r in save.get("history", {}).get(k, [])
                            if r["team"] < len(db.franchises) and r["year"] < yr_now})
        age_ = db.age(k, day(mv["day"]))
        prospect_ = bool((save.get("prospects") or {}).get(k, int((db.players.get(k) or {}).get(43) or 0)))
        star_ = (save.get("stars") or {}).get(k, int((db.players.get(k) or {}).get(42) or 0))
        star_up = star_ >= 3 and age_ is not None and age_ <= 25 and len(mlb_years) <= 2
        # (up already this season: an earlier call-up to a big-league club in the log)
        up_before = any(m_["player"] == k and m_["team"] in rec and m_["day"] < mv["day"] and
                        day(m_["day"]).year == day(mv["day"]).year for m_ in save["moves"])
        if signed:
            sub = "Signed"
            head = P("h", f"{db.club(org)} sign {last(k)}", f"{last(k)} signs with {db.club(org)}",
                     f"{db.club(org)} add {last(k)}", f"{last(k)} joins {db.club(org)}", f"{db.club(org)} land {last(k)}",
                     f"{last(k)} agrees to terms with {db.club(org)}", f"{db.club(org)} pick up {last(k)}")
            # (leaving the club of his whole career, five seasons or more: that's the headline)
            big_ = len(db.franchises)
            yr_ = day(mv["day"]).year + (0 if day(mv["day"]).month >= 4 else -1)
            runs_ = [(r["year"], db.org_of.get(db.team_at(r["team"]), db.team_at(r["team"])))
                     for r in save["history"].get(k, []) if r["team"] < big_ and r["year"] <= yr_]
            if runs_ and to in rec:
                home_ = max(runs_)[1]
                if home_ != org and len({y for y, _ in runs_}) >= 5 and all(c_ == home_ for _, c_ in runs_):
                    n_ = len({y for y, _ in runs_})
                    head = P("lh", f"{last(k)} leaves {db.club(home_)} after {n_} seasons",
                             f"{last(k)} ends {n_}-year run with {db.club(home_)}",
                             f"After {n_} seasons, {last(k)} leaves {db.club(home_)} for {db.club(org)}",
                             f"{last(k)} departs {db.club(home_)}, signs with {db.club(org)}")
            body = (P("b", f"The {db.full(org)} signed {who(k)} and assigned him to {db.farm(to)}.",
                      f"{who(k)} has signed with the {db.full(org)}, who sent him to {db.farm(to)}.",
                      f"The {db.full(org)} signed {who(k)}; he'll start out at {db.farm(to)}.",
                      f"{who(k)} is the newest member of the {db.full(org)} organization, assigned to {db.farm(to)}.",
                      f"The {db.full(org)} brought in {who(k)} and sent him to {db.farm(to)}.",
                      f"{db.farm(to)} has a new player: the {db.full(org)} signed {who(k)}.")
                    if to != org else
                    P("b", f"The {db.full(org)} signed {who(k)}.", f"{who(k)} has signed with the {db.full(org)}.",
                      f"The {db.full(org)} added {who(k)}, signing him to the big-league roster.",
                      f"{who(k)} is joining the {db.full(org)}.", f"The {db.full(org)} brought in {who(k)}.",
                      f"{who(k)} agreed to terms with the {db.full(org)}."))
        elif up and before == to:
            sub = "Assigned"
            head = f"{last(k)} stays with {db.city(to)}"
            body = f"{who(k)} was assigned to the {db.full(to)}."
        elif up and (prospect_ or star_up):
            # (a top prospect, or a young player the game makes a star, getting the call: that's the headline)
            sub = "Call-up"
            frm = f" from {db.farm(before)}" if same_org and before != to else ""
            head, body = prospect_up_story(P, dict(
                club=db.club(to), full=db.full(to), who=who(k), last=last(k), frm=frm,
                what="top prospect" if prospect_ else "young star", age=age_, years=mlb_years,
                earlier=up_before))
            score *= 1.6
        elif up:
            sub = "Call-up"
            head = P("h", f"{db.club(to)} call up {last(k)}", f"{last(k)} called up by {db.club(to)}",
                     f"{db.club(to)} bring up {last(k)}", f"{last(k)} gets the call from {db.club(to)}", f"{last(k)} promoted to {db.club(to)}",
                     f"{db.club(to)} promote {last(k)}", f"{last(k)} up with {db.club(to)}")
            frm = f" from {db.farm(before)}" if same_org and before != to else ""
            body = P("b", f"The {db.full(to)} called up {who(k)}{frm}.",
                     f"{who(k)} is headed to the big leagues: the {db.full(to)} called him up{frm}.",
                     f"The {db.full(to)} brought up {who(k)}{frm}.",
                     f"{who(k)} got the call to the {db.full(to)}{frm}.",
                     f"The {db.full(to)} promoted {who(k)}{frm}.", f"{who(k)} is up with the {db.full(to)}{frm}.")
        elif same_org and before in rec and len(mlb_years) >= 5:
            # (a long-time big leaguer sent to the minors: that's the headline)
            sub = "Sent down"
            pit_ = k in stats["pit"] and k not in stats["bat"] or (db.save_code.get(k) in (0, 10))
            now_, how_ = form_text(stats["pit" if pit_ else "bat"].get(k), pit_)
            then_, then_pit = last_season_line(k, yr_now)
            head, body = veteran_down_story(P, dict(
                club=db.club(org), full=db.full(org), who=who(k), last=last(k), farm=db.farm(to), n=len(mlb_years),
                run=streak_from(mlb_years, yr_now), age=age_, now=now_, how=how_,
                before=form_text(then_, then_pit, past=True)[0] if then_ is not None else "",
                then=form_text(then_, then_pit)[0] if then_ is not None else "",
                contract=(save.get("contracts") or {}).get(k), year=yr_now, left=season_left(org, mv["day"])))
            score *= 1.6
        elif same_org and before in rec:
            sub = "Sent down"
            head = P("h", f"{db.club(org)} send {last(k)} down", f"{last(k)} optioned to {db.city(to)}",
                     f"{db.club(org)} option {last(k)}", f"{last(k)} back to the minors", f"{last(k)} sent down by {db.club(org)}",
                     f"{db.club(org)} demote {last(k)}")
            body = P("b", f"The {db.full(org)} optioned {who(k)} to {db.farm(to)}.",
                     f"{who(k)} is back in the minors: the {db.full(org)} sent him to {db.farm(to)}.",
                     f"The {db.full(org)} sent {who(k)} down to {db.farm(to)}.",
                     f"{who(k)} was sent to {db.farm(to)} by the {db.full(org)}.",
                     f"The {db.full(org)} returned {who(k)} to {db.farm(to)}.",
                     f"{who(k)} heads back to {db.farm(to)}.")
        elif same_org and before == to:
            sub = "Assigned"
            head = f"{last(k)} assigned to {db.city(to)}"
            body = f"{who(k)} was assigned to {db.named(to)}."
        elif same_org:
            sub = "Farm move"
            head = P("h", f"{last(k)} moves to {db.city(to)}", f"{last(k)} heads to {db.city(to)}", f"{last(k)} reassigned to {db.city(to)}",
                     f"{db.club(org)} move {last(k)} to {db.city(to)}", f"New stop for {last(k)}: {db.city(to)}", f"{last(k)} on the move to {db.city(to)}")
            body = P("b", f"The {db.full(org)} moved {who(k)} from {db.farm(before)} to {db.farm(to)}.",
                     f"{who(k)} is moving from {db.farm(before)} to {db.farm(to)}.",
                     f"The {db.full(org)} shifted {who(k)} from {db.farm(before)} to {db.farm(to)}.",
                     f"{who(k)} goes from {db.farm(before)} to {db.farm(to)}.",
                     f"The {db.full(org)} reassigned {who(k)} to {db.farm(to)}, from {db.farm(before)}.",
                     f"{who(k)} heads to {db.farm(to)}, leaving {db.farm(before)}.",
                     f"Next stop for {who(k)}: {db.farm(to)}, from {db.farm(before)}.")
        else:
            sub = "Assigned"
            head = f"{last(k)} assigned to {db.city(to)}"
            body = f"{who(k)} was assigned to {db.named(to)}."
        cause = None
        if sub in ("Call-up", "Sent down") and org in db.franchises:
            cause = il_cause(k, db.franchises.index(org), mv["day"], sub == "Call-up")
            if cause:
                q_, t_ = cause
                body += il_link(P, dict(up=sub == "Call-up", who=who(q_), gap=mv["day"] - t_["placed"],
                                        length=t_["length"], injury=db.injury(t_["kind"]) if t_.get("kind") else "",
                                        pitcher=db.save_code.get(k) in (0, 10),
                                        same=(db.save_code.get(q_) in (0, 10)) == (db.save_code.get(k) in (0, 10))))
        add(score, "Roster move", head, body, mv["day"], [to], [k] + ([cause[0]] if cause else []), sub)
        stories[-1]["move"] = mv
        stories[-1]["from_"] = before if before is not NEW else None

    new_closers_and_blocks()
    hurt_keys = {h["player"] for h in save["hurt"]}
    POS_AT = {"C": "catcher", "1B": "first base", "2B": "second base", "3B": "third base", "SS": "shortstop",
              "OF": "the outfield", "DH": "designated hitter"}
    IN_AT = lambda at: ("in " if at == "the outfield" else "at ") + at

    def fill_in(k, t, days):
        """who takes his place: for a hitter, the teammate at his position with the most at-bats (the backup usually
        gets the time); and a call-up by his club since he got hurt (a hitter for a hitter, an arm for an arm), as the
        roster move. A sentence or two, and the players named"""
        pit = db.pos(k) in ("RHP", "LHP")
        out_, named_ = [], []
        backup = None
        if not pit and t in rec:
            p_ = db.pos(k)
            idx = teams.index(t) if t in teams else None
            mates = [q for q in (save["rosters"].get(idx, []) if idx is not None else []) if q != k
                     and q not in hurt_keys and db.pos(q) == p_]
            ab = lambda q: (stats or {}).get("bat", {}).get(q, {}).get("ab", 0)
            top_ = max([ab(k)] + [ab(q) for q in mates]) if mates else 0
            if p_ == "OF":  # (three outfielders play every day: the fill-in is the fourth, off the bench)
                mates = [q for q in mates if ab(q) < 0.75 * top_ or not top_]
            seen_ = lineup_fill(save, k, t, today) if today else None
            if seen_ and p_ in POS_AT:  # (the lineups say who's played there since: no guessing)
                q_, n_, of_, pos_word = seen_
                backup = q_
                out_.append(_pick(f"{k}{t}fillx",
                                  f"{who(q_, False)} has started {'all ' + _num(of_) if n_ == of_ else _num(n_) + ' of the ' + _num(of_)} "
                                  f"games at {pos_word} since he went down.",
                                  f"Since he got hurt, {who(q_, False)} has made {_num(n_)} of the {_num(of_)} starts at {pos_word}."
                                  if n_ != of_ else f"Since he got hurt, every start at {pos_word} has gone to {who(q_, False)}.",
                                  f"{who(q_, False)} has taken over at {pos_word}, starting {_num(n_)} of {_num(of_)} games.",
                                  f"The job at {pos_word} has gone to {who(q_, False)}: {_num(n_)} starts in {_num(of_)} games.",
                                  f"{who(q_, False)} has filled in at {pos_word}, starting {_num(n_)} of {_num(of_)}.",
                                  f"{who(q_, False)} has gotten the starts at {pos_word}: {_num(n_)} of {_num(of_)}."))
                named_.append(q_)
            elif mates and p_ in POS_AT:
                backup = max(mates, key=ab)
                at = POS_AT[p_]
                out_.append(_pick(f"{k}{t}fill", f"{who(backup, False)} should get the at-bats {IN_AT(at)} while he's out.",
                                  f"His absence opens the door for {who(backup, False)} {IN_AT(at)}.",
                                  f"Expect {who(backup, False)} to see more time {IN_AT(at)}.",
                                  f"{who(backup, False)} is the next man up {IN_AT(at)}.",
                                  f"{who(backup, False)} figures to cover {IN_AT(at)}.",
                                  f"The playing time {IN_AT(at)} should go to {who(backup, False)}."))
                named_.append(backup)
            elif p_ in POS_AT and idx is not None:  # (no one else listed there: a teammate whose secondary covers it)
                code_ = listed_code(db, k)
                cover = [q for q in save["rosters"].get(idx, []) if q != k and q not in hurt_keys
                         and code_ in second_spots(db, q)]
                if cover:
                    backup = max(cover, key=ab)
                    at = POS_AT[p_]
                    out_.append(_pick(f"{k}{t}fill2",
                                      f"No one else is listed {IN_AT(at)}, but {who(backup, False)} can play there: it's "
                                      "his secondary position.",
                                      f"With no true backup, {who(backup, False)}, who lists it as his secondary "
                                      f"position, could slide over to {at}.",
                                      f"The likely fill-in is {who(backup, False)}, who can play {IN_AT(at)} as his "
                                      "secondary position.",
                                      f"{who(backup, False)}, who lists it as his secondary position, is the best bet to "
                                      f"cover {IN_AT(at)}.",
                                      f"{who(backup, False)} can slide over to {at}; it's listed as his secondary position.",
                                      f"There's no natural backup, but {who(backup, False)} has {at} "
                                      "as his secondary position."))
                    named_.append(backup)
        since = today - min(days, 15) if today else 0
        ups = [s_ for s_ in stories if s_["sub"] == "Call-up" and s_["raw_teams"][:1] == [t] and s_["day"] >= since
               and s_["players"] and (db.pos(s_["players"][0]) in ("RHP", "LHP")) == pit
               and s_["players"][0] != backup]
        if ups:
            m = max(ups, key=lambda s_: db.importance(s_["players"][0]))["players"][0]
            fr_ = next((s_.get("from_") for s_ in ups if s_["players"][0] == m), None)
            frm = f" from {db.farm(fr_)}" if fr_ is not None and fr_ not in rec and db.farm(fr_) else ""
            out_.append(_pick(f"{k}{t}up",
                              *((f"The {db.club(t)} called up {who(m, False)}{frm} for the roster spot.",
                                 f"{who(m, False)} comes up{frm} to fill out the bench.",
                                 f"His roster spot goes to {who(m, False)}, called up{frm}.")
                                if out_ else
                                (f"The {db.club(t)} called up {who(m, False)}{frm} to take his spot.",
                                 f"{who(m, False)} comes up{frm} to fill in.",
                                 f"His roster spot goes to {who(m, False)}, called up{frm}.",
                                 f"To replace him, the {db.club(t)} brought up {who(m, False)}{frm}."))))
            named_.append(m)
        return " ".join(out_), named_

    for h in save["hurt"]:
        k, days = h["player"], h["days"]
        t = team_of.get(k)
        big_club = t in rec
        imp = db.importance(k)
        # the longer he's out and the bigger he is, the bigger the story; farm teams' injuries stay in the report
        length = min(days, 120) / 30
        score = WEIGHTS["injury"] * imp * (0.4 + length) * (contention(t) if t else 1.0) * (1 if big_club else 0.12)
        if postseason and db.org_of.get(t, t) not in in_playoffs:  # (a club whose season's over)
            score *= 0.2
        back = day(today + days) if today else None
        kind = db.injury(h["kind"])
        rest_of_year = bool(season_end and today + days > season_end)
        postseason_ = postseason and big_club  # (a minor leaguer's season is over: "the year", not "the postseason")
        span = "the postseason" if postseason_ else "the year" if postseason else "the season"
        out = (f"for the postseason ({_out_for(days)})" if postseason_ else
               f"for the rest of the year ({_out_for(days)})" if postseason else
               f"for the rest of the season ({_out_for(days)})") if rest_of_year else _out_for(days)
        where = f" ({db.tag(t)})" if t else ""
        short_out = f"for {span}" if rest_of_year else _out_for(days)
        sd_ = f"{k}{today}ij"
        L_ = last(k)
        if days <= 3 and not rest_of_year:
            head = _pick(sd_, f"{L_} day-to-day", f"{L_} banged up, day-to-day", f"{L_} nursing a minor injury", f"{L_} dealing with a minor injury", f"{L_} listed day-to-day",
                         f"Minor injury for {L_}")
        elif big_club and imp > 0.5:
            head = (_pick(sd_, f"{db.club(t)} lose {L_} for {span}", f"{L_} done for {span}",
                          f"Season over for {L_}" if span == "the season" else f"{L_} done for {span}",
                          f"{db.club(t)} without {L_} the rest of the way", f"{L_} out for {span}", f"No more {L_} for {db.club(t)} this year"
                          if span == "the season" else f"{L_} out for {span}") if rest_of_year else
                    _pick(sd_, f"{db.club(t)} lose {L_} for {short_out}", f"{L_} sidelined {short_out}",
                          f"{L_} to miss {short_out}", f"{db.club(t)} without {L_} for {short_out}", f"{L_} out {short_out}", f"{L_} hurt, out {short_out}"))
        else:
            head = (_pick(sd_, f"{L_} out for {span}", f"{L_} done for {span}", f"{L_} sidelined for {span}", f"{L_} lost for {span}", f"Bad news for {db.club(t)}: {L_} out for {span}",
                          f"{L_} won't be back this {'year' if span == 'the year' else 'season'}" if span != "the postseason" else f"{L_} out for {span}") if rest_of_year else
                    _pick(sd_, f"{L_} out {short_out}", f"{L_} sidelined {short_out}", f"{L_} to miss {short_out}",
                          f"{L_} hurt, out {short_out}", f"{db.club(t)}' {L_} out {short_out}" if db.club(t).endswith(("s", "ox")) else
                          f"{db.club(t)}'s {L_} out {short_out}", f"Injury sidelines {L_} {short_out}"))
        if h["kind"] == 49:  # a suspension, not an injury
            left_ = _out_for(days)
            back_ = day(today + days) if today and days > 3 else None
            ret = f"{back_.strftime('%B')} {back_.day}" if back_ else ""
            body = _pick(f"{k}{today}sus",
                         f"{who(k)}{where} is suspended, with {left_} left to serve" + (
                             f"; he can return around {ret}." if ret else "."),
                         f"{who(k)}{where} is serving a suspension and can return around {ret}." if ret else
                         f"{who(k)}{where} is serving a suspension with {left_} to go.",
                         f"{who(k)}{where} has {left_} left on a suspension" + (
                             f" and is due back around {ret}." if ret else "."),
                         f"{who(k)}{where} remains suspended, {left_} to go" + (f"; he's eligible around {ret}." if ret else "."),
                         f"A suspension is keeping {who(k)}{where} out, with {left_} left" + (
                             f"; expect him back around {ret}." if ret else "."),
                         f"{who(k)}{where} is still out on suspension ({left_} left)" + (f", back around {ret}." if ret else "."))
            add(score * 0.6, "Suspension", _pick(f"{k}{today}sh", f"{last(k)} suspended",
                                                 f"{last(k)} serving suspension", f"{last(k)} out on suspension", f"Suspension sidelines {last(k)}",
                                                 f"{last(k)} still suspended", f"{last(k)} sits, suspended"), body, today, [t] if t else [], [k])
            stories[-1].update(days=days, big_club=big_club)
            continue
        with_ = f" with {kind}" if kind else ""
        ret_ = f"{back.strftime('%B')} {back.day}" if back else ""
        if rest_of_year:
            body = _pick(sd_ + "b", f"{who(k)}{where} is out{with_} for the rest of {span}.",
                         f"{who(k)}{where} won't be back this {'year' if span == 'the year' else 'season'}" +
                         (f": {kind}, about {_out_for(days).replace('about ', '')} to heal." if kind else "."),
                         f"{who(k)}{where} is done for {span}{with_}.",
                         f"{span[0].upper() + span[1:]} is over for {who(k)}{where}{with_}.",
                         f"{who(k)}{where} has been lost for {span}{with_}.")
        elif ret_:
            out_f = ("for " + out) if days <= 10 else out  # ("out for 3 days", "out about 2 weeks")
            body = _pick(sd_ + "b", f"{who(k)}{where} is out{with_} {out_f}, expected back around {ret_}.",
                         f"{who(k)}{where} will miss {out}{with_} and should be back around {ret_}.",
                         f"{who(k)}{where} is sidelined{with_}; the {('club' if big_club else 'team')} expects him back "
                         f"around {ret_} ({out}).",
                         f"{who(k)}{where} is hurt{with_}. He'll miss {out}, with a return around {ret_}.",
                         f"{who(k)}{where} went down{with_} and is out {out_f}; look for him back around {ret_}.",
                         f"{who(k)}{where} has landed on the shelf{with_}. The timetable: {out}, back around {ret_}."
                         if days > 10 else f"{who(k)}{where} is out{with_} {out_f}, back around {ret_}.",
                         f"The {('club' if big_club else 'team')} will be without {who(k)}{where}{with_} for {out}; "
                         f"he's due back around {ret_}." if days > 10 else
                         f"{who(k)}{where} is nursing {kind or 'an injury'} and should return around {ret_}.")
        else:
            body = f"{who(k)}{where} is out{with_} {out}."
        if kind and big_club and imp > 0.5 and days > 3:  # (the headline names it: "Padres lose Park to a torn rotator cuff")
            head = f"{db.club(t)} lose {last(k)} to {kind}" + (" for the season" if rest_of_year else "")
        # (his history: his trips to the list this season, and the same injury before, from League News' ledger)
        tr_ = [t_ for t_ in trips if t_["player"] == k]
        yr_ = day(today).year if today else None
        this_yr = sorted({t_["placed"] for t_ in tr_ if yr_ and day(t_["placed"]).year == yr_})
        now_t = max((t_ for t_ in tr_ if t_.get("off") is None), key=lambda t_: t_["placed"], default=None)
        same_ = [t_["placed"] for t_ in tr_ if t_.get("kind") == h["kind"] and t_.get("off") is not None
                 and (not now_t or t_["placed"] != now_t["placed"]) and yr_ and day(t_["placed"]).year >= yr_ - 1]
        on_list = k in save.get("listed", {})
        if big_club and h["kind"] != 49 and ((len(this_yr) >= 2 if on_list else len(this_yr) >= 1) or same_):
            body += il_history_line(P_hist(k), dict(n=len(this_yr), on_list=on_list,
                                                    same=max(same_) if same_ else None, injury=kind,
                                                    last_year=bool(same_) and day(max(same_)).year < yr_))
        repl = None
        if big_club and imp > 0.35 and days >= 10 and not (postseason and db.org_of.get(t, t) not in in_playoffs):
            line_, repl = fill_in(k, t, days)
            if line_:
                body += " " + line_
        add(score, "Injury", head, body, today, [t] if t else [], [k] + list(repl or []))
        stories[-1].update(days=days, big_club=big_club,
                           injury=dict(player=k, team=t, kind=kind, days=days, season=bool(rest_of_year)))

    # healed but still on a disabled list (his club hasn't activated him yet): in the report, not a headline; the
    # days left on the list as the game's Disabled List screen counts them, from the next game day
    still_hurt = {h["player"] for h in save["hurt"]}
    now = next_day or today
    for k, (i, back, length) in save.get("listed", {}).items():
        if k in still_hurt:
            continue
        t = team_of.get(k)
        where = f" ({db.tag(t)})" if t else ""
        left = max(0, back + length - now) if back and now else 0
        sh_ = f"{k}{back}hl"
        days_ = f"in {left} day{'s' if left != 1 else ''}"
        body = (_pick(sh_, f"{who(k)}{where} is healthy, eligible to come off the {length}-day disabled list {days_}.",
                      f"{who(k)}{where} is healthy again; he can come off the {length}-day disabled list {days_}.",
                      f"{who(k)}{where} has recovered and can be activated from the {length}-day disabled list "
                      f"{days_}.",
                      f"{who(k)}{where} is ready; he's eligible to return from the {length}-day disabled list {days_}.",
                      f"Good news for {who(k)}{where}: he's healthy and can come off the {length}-day disabled list {days_}.",
                      f"{who(k)}{where} is cleared and can come off the {length}-day disabled list {days_}.") if left else
                _pick(sh_, f"{who(k)}{where} is healthy, eligible to come off the {length}-day disabled list now.",
                      f"{who(k)}{where} is healthy and can come off the {length}-day disabled list whenever his club "
                      "is ready.",
                      f"{who(k)}{where} has recovered; he's eligible to be activated from the {length}-day disabled "
                      "list.",
                      f"{who(k)}{where} is ready to go, eligible to come off the {length}-day disabled list.",
                      f"Whenever his club wants him, {who(k)}{where} is healthy and off the {length}-day disabled list.",
                      f"{who(k)}{where} has been cleared; he can be activated from the {length}-day disabled list."))
        add(0.02 * db.importance(k), "Injury", _pick(sh_ + "h", f"{last(k)} ready to return", f"{last(k)} nearly back",
                                                    f"{last(k)} healthy again", f"{last(k)} cleared to return", f"{last(k)} ready to go",
                                                    f"{last(k)} back to health"), body, today, [t] if t else [], [k])
        stories[-1].update(days=0, big_club=t in rec)

    for st_ in player_streaks(save, save.get("box") or {}, {k: t for k, t in team_of.items() if t in rec}):
        k, t, n_ = st_["player"], st_["team"], st_["n"]
        if st_["kind"] == "hit":
            h_, ab_ = st_["line"]
            head = _pick(f"{k}{today}hs", f"{last(k)}'s hitting streak reaches {n_}", f"{last(k)} extends hit streak to "
                         f"{n_}", f"{last(k)} has hit in {n_} straight", f"{n_} straight games with a hit for {last(k)}", f"{last(k)} keeps hitting: {n_} straight", f"{last(k)} stretches streak to {n_} games",
                         f"Hit streak at {n_} for {last(k)}")
            body = (f"{who(k)} ({db.tag(t)}) has hit safely in {n_} straight games, going {h_}-for-{ab_} "
                    f"({rate3(h_ / ab_)}) in that stretch.")
            score = WEIGHTS["week"] * (0.5 + (n_ - 10) / 8) * contention(t)
        else:
            ins = f"{n_ // 3}" + (f" {n_ % 3}/3" if n_ % 3 else "")
            what = "without allowing an earned run" if st_["earned"] else "scoreless innings"
            head = _pick(f"{k}{today}sc", f"{last(k)} runs scoreless streak to {ins} innings",
                         f"{ins} straight scoreless innings for {last(k)}", f"{last(k)} keeps putting up zeros",
                         f"{last(k)} hasn't allowed a run in {ins} innings", f"{ins} scoreless innings in a row for {last(k)}",
                         f"Nobody is scoring off {last(k)}")
            if st_["earned"]:
                head = _pick(f"{k}{today}sc", f"{last(k)}: {ins} innings without an earned run",
                             f"{last(k)} keeps putting up zeros", f"{ins} innings and no earned runs for {last(k)}",
                             f"{last(k)}'s streak without an earned run reaches {ins}", f"{last(k)} stays stingy", f"{last(k)} keeps 'em off the board")
            body = (f"{who(k)} ({db.tag(t)}) has gone {ins} innings {what}." if st_["earned"] else
                    f"{who(k)} ({db.tag(t)}) has thrown {ins} {what} in a row.")
            score = WEIGHTS["week"] * (0.5 + (n_ - 54) / 30) * contention(t)
        add(score, "Hot streak", head, body, today, [t], [k])

    for t, m_ in magic.items():  # (a division leader close to clinching: the magic number, the last stretch)
        to_play = sched_len.get(t, season_len) - sum(rec[t])
        if 0 < m_ <= min(7, to_play) and sum(rec[t]) >= 0.8 * sched_len.get(t, season_len):
            dv_ = next(d["name"] for d in divisions if d["rows"][0]["team"] == t)
            rival = min((r for d in divisions if d["rows"][0]["team"] == t for r in d["rows"][1:]),
                        key=lambda r: r["gb"])
            od_ = odds.get(t, (None,))[0]
            head = _pick(f"{t}{today}mg", f"{db.club(t)}' magic number: {m_}" if db.club(t).endswith(("s", "Sox")) else
                         f"{db.club(t)}'s magic number: {m_}", f"{db.club(t)} closing in: magic number {m_} in the {dv_}"
                         if m_ > 1 else f"{db.club(t)} one away from the {dv_} title",
                         f"{db.club(t)} close in on the {dv_}: magic number {m_}",
                         f"Countdown to the {dv_} title: {m_} for the {db.club(t)}",
                         f"{db.club(t)} can almost taste the {dv_} title" if m_ <= 3 else
                         f"{db.club(t)} closing in on the {dv_}",
                         f"Magic number {m_} for the {db.club(t)}")
            body = (f"Any combination of {_num(m_)} {db.club(t)} wins and {db.club(rival['team'])} losses clinches the "
                    f"{dv_} for the {db.full(t)}" + (f", up {rival['gb']:g} with {sched_len.get(t, season_len) - sum(rec[t])}"
                                                    " to play." if rival["gb"] else ".") +
                    (f" They win it in {od_:.0f}% of the simulated finishes." if od_ is not None and od_ < 99.5 else ""))
            if m_ == 1:
                body = (f"One more {db.club(t)} win, or one more {db.club(rival['team'])} loss, and the {dv_} belongs to "
                        f"the {db.full(t)}.")
            add(WEIGHTS["week"] * (1.6 - m_ / 10) * contention(t), "Race", head, body, today,
                [t, rival["team"]], [])

    # back from the disabled list: hurt at the previous edition (save["prev"]: the backup before the newest game),
    # healthy and off the list now, on a big-league roster; how long he was out from the earliest backup that has him
    # hurt (the game's count, when the backups don't go back that far)
    prev_s = save.get("prev")
    if prev_s and not postseason:
        listed_now = set(save.get("listed", {}))
        was = {h["player"]: h for h in prev_s.get("hurt", [])}
        for k, h in was.items():
            t = team_of.get(k)
            if k in still_hurt or k in listed_now or t not in rec:
                continue
            imp = db.importance(k)
            if imp < 0.35:
                continue
            kind = db.injury(h["kind"])
            out_days = h.get("out") or None
            sus = h["kind"] == 49  # (back from a suspension: he wasn't hurt, or on the list)
            body = _pick(f"{k}{today}ret", f"{who(k)} ({db.tag(t)}) is back from a suspension.",
                         f"The {db.club(t)} have {who(k)} back from a suspension.",
                         f"{who(k)} ({db.tag(t)}) returned after serving a suspension.") if sus else \
                _pick(f"{k}{today}ret",
                         f"{who(k)} ({db.tag(t)}) is back" + (f" from {kind}" if kind else "") + ".",
                         f"{who(k)} ({db.tag(t)}) has come off the disabled list" +
                         (f", healed from {kind}" if kind else "") + ".",
                         f"The {db.club(t)} have {who(k)} back" + (f" after {kind}" if kind else "") + ".",
                         f"{who(k)} ({db.tag(t)}) returned to action" + (f" after {kind}" if kind else "") + ".",
                         f"{who(k)} ({db.tag(t)}) is off the disabled list" + (f", over {kind}" if kind else "") + ".",
                         f"The {db.club(t)} activated {who(k)}" + (f", back from {kind}" if kind else "") + ".")
            line_ = None
            st_ = (stats or {}).get("pit" if db.pos(k) in ("RHP", "LHP") else "bat", {}).get(k)
            if st_ and st_.get("ab"):
                line_ = f"{rate3(st_['h'] / st_['ab'])} with {st_['hr']} HR and {st_['rbi']} RBI"
            elif st_ and st_.get("outs"):
                line_ = f"{st_.get('w', 0)}-{st_.get('l', 0)} with a {27 * st_['er'] / st_['outs']:.2f} ERA"
            if line_:
                hit_ = "hitting " if line_.startswith(".") else "at "
                body += _pick(f"{k}{today}rl", f" He was {hit_}{line_} before he sat out.",
                              f" He'd been {hit_}{line_}.") if sus else _pick(f"{k}{today}rl", f" He was {'hitting ' if line_.startswith('.') else ''}{line_} when he "
                              "got hurt.", f" He went down {'hitting ' if line_.startswith('.') else 'at '}{line_}.",
                              f" Before the injury he was {'hitting ' if line_.startswith('.') else 'at '}{line_}.",
                              f" He'd been {'hitting ' if line_.startswith('.') else 'at '}{line_}.",
                              f" His line before going down: {line_}.", f" He left {'hitting ' if line_.startswith('.') else 'at '}{line_}.")
            add(WEIGHTS["injury"] * imp * 0.5 * contention(t), "Return",
                _pick(f"{k}{today}rh", f"{last(k)} back from suspension", f"{db.club(t)} get {last(k)} back",
                      f"{last(k)}'s suspension is over") if sus else
                _pick(f"{k}{today}rh", f"{last(k)} back for {db.club(t)}", f"{last(k)} returns", f"{db.club(t)} get "
                      f"{last(k)} back", f"{last(k)} off the disabled list", f"{last(k)} activated by {db.club(t)}",
                      f"{last(k)} back in action"), body, today, [t], [k])

    for g in played:
        win, lose = (g["away"], g["home"]) if g["ar"] > g["hr"] else (g["home"], g["away"])
        wr, lr = max(g["ar"], g["hr"]), min(g["ar"], g["hr"])
        lose_hits = g["hh"] if win == g["away"] else g["ah"]
        ctx = max(contention(g["away"]), contention(g["home"]))
        if lose_hits == 0:
            bx_ = (save.get("box") or {}).get(game_key(g))
            pw_ = (bx_ or {}).get("pit", {}).get(win, [])
            bl_ = (bx_ or {}).get("bat", {}).get(lose, [])
            head_ = (f"No-hitter! {db.club(win)} blank {db.city(lose)}" if not lr else
                     f"No-hitter! {db.club(win)} hold {db.city(lose)} hitless")
            body_ = f"{db.club(win)} {wr}, {db.club(lose)} {lr}: not one hit for {db.city(lose)}."
            ks_ = sum(r[6] for r in pw_)
            if len(pw_) == 1:
                k_, outs_ = pw_[0][0], pw_[0][1]
                perfect = not pw_[0][5] and bl_ and sum(r[1] for r in bl_) == outs_
                L_ = last(k_)
                head_ = (_pick(f"{k_}pg", f"Perfect! {L_} retires all {outs_}", f"{L_} throws a perfect game",
                               f"Perfection for {L_}", f"{L_} is perfect against {db.city(lose)}", f"Perfect game for {L_}",
                               f"27 up, 27 down: {L_} is perfect" if outs_ == 27 else f"Nobody reaches against {L_}") if perfect else
                         _pick(f"{k_}nh", f"{L_} no-hits {db.city(lose)}", f"No-hitter for {L_}",
                               f"{L_} throws a no-hitter", f"{L_} holds {db.city(lose)} hitless",
                               f"No hits for {db.city(lose)} against {L_}", f"{L_} pitches a no-hitter"))
                body_ = (f"{who(k_, False)} " + ("retired all " + str(outs_) + f" {db.club(lose)} he faced"
                                                 if perfect else f"no-hit the {db.club(lose)}") +
                         (f", striking out {_num(ks_)}," if ks_ else "") + f" in {_an(wr)} {wr}-{lr} "
                         f"{db.club(win)} win.")
                stories_players = [k_]
            elif len(pw_) > 1:
                names_ = [last(r[0]) for r in pw_]
                head_ = (f"{names_[0]}, {names_[1]} combine on no-hitter" if len(names_) == 2 else
                         f"{_num(len(names_)).capitalize()} {db.club(win)} pitchers combine on no-hitter")
                full_ = [who(r[0], False) for r in pw_]
                body_ = (", ".join(full_[:-1]) + (", and " if len(full_) > 2 else " and ") + full_[-1] +
                         f" held the {db.club(lose)} without a hit in {_an(wr)} {wr}-{lr} win.")
                stories_players = [r[0] for r in pw_]
            else:
                stories_players = []
            add(WEIGHTS["no_hitter"] * ctx * (1.3 if len(pw_) == 1 else 1), "No-hitter", head_, body_, g["day"],
                [win, lose], stories_players)
            stories[-1]["game"] = g
        elif g["innings"] >= 13:
            sd_ = f"{g['day']}{win}mr"
            add(WEIGHTS["long_game"] * ctx, "Marathon",
                _pick(sd_, f"{db.club(win)} outlast {db.city(lose)} in {g['innings']}",
                      f"{db.club(win)} win in {g['innings']} innings", f"{db.club(win)} top {db.city(lose)} in "
                      f"{g['innings']}", f"{g['innings']} innings, and the {db.club(win)} win", f"{db.club(win)} survive {g['innings']}-inning marathon",
                      f"{db.club(win)} finally beat {db.city(lose)} in {g['innings']}"),
                _pick(sd_ + "b", f"{db.club(win)} {wr}, {db.club(lose)} {lr} after {g['innings']} innings.",
                      f"It took {g['innings']} innings, but the {db.club(win)} beat the {db.club(lose)}, {wr}-{lr}.",
                      f"The {db.club(win)} outlasted the {db.club(lose)} {wr}-{lr} in {g['innings']} innings.",
                      f"A long game ended with the {db.club(win)} on top, {wr}-{lr}, after {g['innings']} innings.",
                      f"After {g['innings']} innings, the {db.club(win)} finally put away the {db.club(lose)}, {wr}-{lr}.",
                      f"The {db.club(win)} and {db.club(lose)} went {g['innings']} innings before the {db.club(win)} "
                      f"won it, {wr}-{lr}."),
                g["day"], [win, lose])
            stories[-1]["game"] = g
        elif wr - lr >= 10:
            sd_ = f"{g['day']}{win}rt"
            add(WEIGHTS["blowout"] * ctx, "Rout", _pick(sd_, f"{db.club(win)} rout {db.city(lose)}, {wr}-{lr}",
                                                        f"{db.club(win)} pound {db.city(lose)}, {wr}-{lr}",
                                                        f"{db.club(win)} run away from {db.city(lose)}",
                                                        f"{db.club(win)} put up {wr} on {db.city(lose)}",
                                                        f"{db.club(win)} cruise, {wr}-{lr}", f"{db.club(win)} hammer {db.city(lose)}, {wr}-{lr}",
                                                        f"{db.club(win)} bury {db.city(lose)}"),
                _pick(sd_ + "b", f"{db.club(win)} {wr}, {db.club(lose)} {lr}.",
                      f"A {wr - lr}-run win for the {db.club(win)}, {wr}-{lr} over the {db.club(lose)}.".replace(
                          "A 8-", "An 8-").replace("A 11-", "An 11-").replace("A 18-", "An 18-"),
                      f"The {db.club(win)} beat the {db.club(lose)} by {wr - lr}, {wr}-{lr}.",
                      f"The {db.club(win)} piled it on, {wr}-{lr} over the {db.club(lose)}.",
                      f"It was never close: {db.club(win)} {wr}, {db.club(lose)} {lr}.",
                      f"The {db.club(lose)} had no answer in {_an(wr)} {wr}-{lr} loss to the {db.club(win)}."), g["day"],
                [win, lose])
            stories[-1]["game"] = g
    for t in teams:
        s = streak(t)
        if s and int(s[1:]) >= 5 and last_day is not None:
            k = int(s[1:])
            hot = s[0] == "W"
            add((WEIGHTS["streak"] + 0.08 * (k - 5)) * contention(t), "Streak",
                _pick(f"{t}{last_day}sh", f"{db.club(t)} win {k} straight", f"{db.club(t)} make it {k} in a row",
                      f"{_num(k).capitalize()} straight for the {db.club(t)}", f"{db.club(t)} streak reaches {k}", f"{db.club(t)} keep winning: {k} straight",
                      f"{db.club(t)} rolling, {k} in a row")
                if hot else
                _pick(f"{t}{last_day}sh", f"{db.club(t)} skid hits {k}", f"{db.club(t)} drop {k} straight",
                      f"{db.club(t)} lose {k} in a row", f"{_num(k).capitalize()} straight losses for the {db.club(t)}", f"{db.club(t)} can't stop losing: {k} straight",
                      f"{db.club(t)} slump reaches {k}"),
                _pick(f"{t}{last_day}st",
                      *([f"The {db.club(t)} are {rec[t][0]}-{rec[t][1]} and rolling.",
                         f"{_num(k).capitalize()} in a row for the {db.club(t)}, now {rec[t][0]}-{rec[t][1]}.",
                         f"The {db.club(t)} ({rec[t][0]}-{rec[t][1]}) can't stop winning."]
                        if hot and rec[t][0] > rec[t][1] else
                        [f"{_num(k).capitalize()} straight wins have the {db.club(t)} at {rec[t][0]}-{rec[t][1]}.",
                         f"The {db.club(t)} ({rec[t][0]}-{rec[t][1]}) are climbing back."] if hot else
                        [f"The {db.club(t)} are {rec[t][0]}-{rec[t][1]} and looking for answers.",
                         f"The {db.club(t)} have dropped {_num(k)} in a row and sit at {rec[t][0]}-{rec[t][1]}.",
                         f"Nothing is going right for the {db.club(t)} ({rec[t][0]}-{rec[t][1]})."])),
                last_day, [t])
            stories[-1]["streak"] = dict(team=t, hot=hot, n=k)
    # the postseason: a series won (or swept), and where a series in progress stands
    for sr in series_all:
        played_ = [g for g in sr["games"] if g["played"]]
        if not played_:
            continue
        last_g = played_[-1]
        a, b = sr["top"], sr["other"]
        if sr["winner"]:
            w = sr["winner"]
            l_ = b if w == a else a
            ww, lw = sr["wins"][w], sr["wins"][l_]
            nxt = {0: f"the {'AL' if sr['league'] == 0 else 'NL'}CS", 1: "the World Series"}.get(sr["round"])
            sv_ = f"{sr['name']}{w}"
            if sr["round"] == 2:
                head = _pick(sv_, f"{db.club(w)} win the World Series", f"{db.club(w)} are world champions",
                             f"{db.club(w)} take the World Series, {ww}-{lw}", f"{db.club(w)} win it all", f"{db.club(w)} are champions",
                             f"{db.club(w)} beat {db.city(l_)} for the title")
            elif lw == 0:
                head = _pick(sv_, f"{db.club(w)} sweep {db.city(l_)}, move on to {nxt}",
                             f"{db.club(w)} sweep their way into {nxt}", f"{db.club(w)} sweep {db.city(l_)}", f"Sweep! {db.club(w)} into {nxt}",
                             f"{db.club(w)} roll past {db.city(l_)} in four" if ww == 4 else f"{db.club(w)} roll past {db.city(l_)} in three",
                             f"{db.club(w)} make quick work of {db.city(l_)}")
            else:
                head = _pick(sv_, f"{db.club(w)} beat {db.city(l_)} {ww}-{lw}, move on to {nxt}",
                             f"{db.club(w)} win the {sr['name']} in {ww + lw}", f"{db.club(w)} headed to {nxt}", f"{db.club(w)} take the {sr['name']}",
                             f"{db.club(w)} eliminate {db.city(l_)}", f"{db.club(w)} advance to {nxt}")
            fin = (last_g['hr'] if last_g['home'] == w else last_g['ar'], last_g['ar'] if last_g['home'] == w else last_g['hr'])
            gw = {0: "none", 1: "one", 2: "two", 3: "three", 4: "four"}
            body = _pick(sv_ + "b", f"The {db.club(w)} won the {sr['name']} {gw.get(ww, ww)} games to {gw.get(lw, lw)} "
                                    f"over the {db.club(l_)}, {fin[0]}-{fin[1]} in the last game.",
                         f"The {db.club(w)} took the {sr['name']} from the {db.club(l_)}, {ww}-{lw}, finishing it "
                         f"with {_an(fin[0])} {fin[0]}-{fin[1]} win.",
                         (f"The {db.club(w)} swept the {db.club(l_)} in the {sr['name']}, closing it out "
                          f"{fin[0]}-{fin[1]}." if lw == 0 else
                          f"The {db.club(w)} beat the {db.club(l_)} in {_num(ww + lw)} games to win the {sr['name']}; the "
                          f"clincher was {fin[0]}-{fin[1]}."),
                         f"The {sr['name']} belongs to the {db.club(w)}, who beat the {db.club(l_)} {ww}-{lw}; the last "
                         f"game ended {fin[0]}-{fin[1]}.",
                         f"A {fin[0]}-{fin[1]} win finished it: the {db.club(w)} took the {sr['name']} from the "
                         f"{db.club(l_)}, {ww}-{lw}.".replace("A 8", "An 8").replace("A 11", "An 11").replace("A 18", "An 18"),
                         f"The {db.club(l_)} are done; the {db.club(w)} won the {sr['name']} {ww}-{lw}, closing it out "
                         f"{fin[0]}-{fin[1]}.")
            body += rematch_note(w, l_, sr["name"]) + october_note(w, sr["round"])
            mvp = series_mvp(sr, save.get("box") or {}, w)
            if mvp:
                k_, words_ = mvp
                body += " " + _pick(sv_ + "m", f"Series MVP: {who(k_)}, who {words_}.",
                                    f"{who(k_)}, the series MVP, {words_}.",
                                    f"The series belonged to {who(k_)}, who {words_}.",
                                    f"{who(k_)} was named series MVP; he {words_}.",
                                    f"No one did more than {who(k_)}, the series MVP, who {words_}.",
                                    f"Series MVP honors went to {who(k_)}, who {words_}.")
            add(WEIGHTS["series_won"] * (1.5 if sr["round"] == 2 else 1 + 0.25 * sr["round"]), "Postseason", head,
                body, last_g["day"], [w, l_], [mvp[0]] if mvp else [])
            stories[-1].update(game=last_g, series=(sr["name"], sr["top"], sr["other"]), mvp=mvp[0] if mvp else None)
        elif sr["leader"]:
            w = sr["leader"]
            l_ = b if w == a else a
            add(WEIGHTS["series_won"] * 0.6, "Postseason", f"{db.club(w)} lead {db.city(l_)} "
                f"{sr['wins'][w]}-{sr['wins'][l_]} in the {sr['name']}",
                f"{sr['best'] // 2 + 1 - sr['wins'][w]} more win{'s' if sr['best'] // 2 + 1 - sr['wins'][w] > 1 else ''} "
                f"and the {db.club(w)} take it.", last_g["day"], [w, l_])
            stories[-1]["game"] = last_g
    # a new division leader since the day before (from the schedule's results)
    if last_day is not None:
        for d in divisions:
            top = d["rows"][0]["team"]
            prev = {r["team"]: [r["w"], r["l"]] for r in d["rows"]}
            for g in played:
                if g["day"] == last_day:
                    for t, won in ((g["away"], g["ar"] > g["hr"]), (g["home"], g["hr"] > g["ar"])):
                        if t in prev:
                            prev[t][0 if won else 1] -= 1
            before = max(prev, key=lambda t: (prev[t][0] / max(sum(prev[t]), 1), prev[t][0]))
            level = next((r["gb"] for r in d["rows"] if r["team"] == before), 1) == 0
            if before != top and sum(rec[top]) >= 10 and not (level and prev[top] == prev[before]):
                add(WEIGHTS["first_place"] * contention(top), "Standings", f"{db.club(top)} pull even with the {db.club(before)}" if level else
                    f"{db.club(top)} take over first",
                    f"The {db.club(top)} and {db.club(before)} are tied for the {d['name']} lead." if level else
                    f"The {db.club(top)} pass {db.city(before)} for the {d['name']} lead.", last_day, [top, before])
                stories[-1]["lead_change"] = dict(division=d, top=top, before=before)

    # the All-Star Game (the schedule's game between the AL and NL All-Stars), once it's played
    for g in all_star:
        if not g["played"]:
            continue
        name = lambda t: str(db.teams.get(t, {}).get(2, "") or "")
        hw = g["hr"] > g["ar"]
        win_t, lose_t = (g["home"], g["away"]) if hw else (g["away"], g["home"])
        w_lg = "American" if name(win_t).startswith("AL") else "National"
        l_lg = "National" if w_lg == "American" else "American"
        hi, lo = max(g["hr"], g["ar"]), min(g["hr"], g["ar"])
        extra = f" in {g['innings']} innings" if g["innings"] > 9 else ""
        add(WEIGHTS["all_star"], "All-Star Game", f"{w_lg[0]}L wins the All-Star Game, {hi}-{lo}",
            f"The {w_lg} League beat the {l_lg} League {hi}-{lo}{extra} in the All-Star Game.", g["day"], [])

    # the races: clinched and eliminated, on the day it happened (the season's games replayed: race_days), and where
    # every race stands now
    race = None
    if sched_len:
        rn = race_numbers({t: rec[t] for t in teams}, sched_len, db)
        rdays = race_days(save, db)
        for t, ev in rdays.items():
            w_, l_ = rec[t]
            lg_name = ("AL", "NL")[int(db.teams[t].get(5, 0)) // 3]
            dname = DIVISIONS[int(db.teams[t].get(5, 0))]
            if "div" in ev:
                add(WEIGHTS["clinch"], "Clinched", _pick(f"{t}{ev['div']}cl", f"{db.club(t)} clinch the {dname}",
                                                         f"{db.club(t)} are {dname} champions",
                                                         f"{dname} title goes to the {db.club(t)}",
                                                         f"{db.club(t)} wrap up the {dname}", f"{dname} is the {db.club(t)}'",
                                                         f"{db.club(t)} lock up the {dname}",
                                                         f"{db.club(t)} win the {dname}"),
                    _pick(f"{t}{ev['div']}cb", f"The {db.full(t)} ({w_}-{l_}) are {dname} champions and headed to the "
                          "postseason.", f"It's official: the {db.full(t)} ({w_}-{l_}) have won the {dname}.",
                          f"The {db.full(t)} clinched the {dname} at {w_}-{l_} and are postseason-bound.",
                          f"Division champions: the {db.full(t)} ({w_}-{l_}) have the {dname} wrapped up.",
                          f"The {dname} belongs to the {db.full(t)}, now {w_}-{l_} and in the postseason.",
                          f"The {db.full(t)} ({w_}-{l_}) have locked up the {dname} and a spot in October.") +
                    title_note(t), ev["div"], [t])
            if "wc" in ev:
                add(WEIGHTS["clinch"] * 0.85, "Clinched", _pick(f"{t}{ev['wc']}cw", f"{db.club(t)} clinch the {lg_name} "
                                                                "wild card", f"{db.club(t)} take the {lg_name} wild card",
                                                                f"{db.club(t)} lock up the {lg_name} wild card",
                                                                f"{db.club(t)} are in: {lg_name} wild card clinched",
                                                                f"Wild card is the {db.club(t)}'",
                                                                f"{db.club(t)} punch {lg_name} wild card ticket"),
                    f"The {db.full(t)} ({w_}-{l_}) have the {lg_name} wild card and a place in the postseason.",
                    ev["wc"], [t])
            if "out" in ev:
                left_then = sched_len[t] - sum(1 for g in save["games"] if g["played"] and g["day"] <= ev["out"]
                                               and t in (g["home"], g["away"]))
                add(WEIGHTS["eliminated"] * contention(t), "Eliminated",
                    _pick(f"{t}{ev['out']}el", f"{db.club(t)} eliminated", f"{db.club(t)} officially out of it",
                          f"No October for the {db.club(t)}", f"{db.club(t)} eliminated from the race", f"{db.club(t)} out of the running",
                          f"{db.club(t)} done for this year"),
                    f"The {db.full(t)} were eliminated from postseason contention" +
                    (f" with {left_then} games left." if left_then > 1 else
                     " on the season's last day." if left_then == 0 else " with one game left."), ev["out"], [t])
        out_now = {t for t, ev in rdays.items() if "out" in ev}
        most_left = max(sched_len[t] - sum(rec[t]) for t in teams)
        watch_series = (series_to_watch(save, db, rec, leader_gb, wildcard, next_day, sched_len, out_now)
                        if games_played and most_left <= WATCH_FROM * season_len else [])
        race = dict(numbers=rn, days=rdays, stretch=stretch_run(sched_len, {t: rec[t] for t in teams}),
                    series=watch_series,
                    left={t: sched_len[t] - sum(rec[t]) for t in teams}, length=season_len)
    watch = None if postseason else deadline_watch(save, db, today, rec, leader_gb, wildcard, runs, team_of, stories,
                                                      next_day)
    if watch and watch["days"] >= 0:  # the trade block's biggest names, as the talk before the deadline
        for b in watch["block"][:3]:
            k, t = b["player"], b["team"]
            fits = [f"the {db.club(x)}" for x in b["fits"][:2]]
            role = ROLE_NAMES.get(b["role"], "").replace("a ", "", 1).replace("an ", "", 1)
            contract = ("in the last year of his contract" if b.get("fa") else
                        f"with {_num(b['years'])} years left on his deal" if b["years"] > 1 else "")
            body = (_pick(f"{k}{today // 7}tb", f"The {db.club(t)} ({rec[t][0]}-{rec[t][1]}) have {who(k)} on the trading block",
                          f"{who(k)} is available, and the {db.club(t)} ({rec[t][0]}-{rec[t][1]}) are taking calls",
                          f"At {rec[t][0]}-{rec[t][1]}, the {db.club(t)} are open to moving {who(k)}",
                          f"The {db.club(t)} ({rec[t][0]}-{rec[t][1]}) are shopping {who(k)}",
                          f"{who(k)} could be moved, with the {db.club(t)} at {rec[t][0]}-{rec[t][1]}",
                          f"The {db.club(t)}, {rec[t][0]}-{rec[t][1]}, will listen on {who(k)}") +
                    (f", {contract}" if contract else "") + "." +
                    (f" {' and '.join(fits)[0].upper()}{' and '.join(fits)[1:]} are among the clubs looking for "
                     f"{ROLE_NAMES.get(b['role'], 'help')}."
                     if fits else ""))
            # (the deadline's rumor, with the clubs interested, in place of a plain "on the block" story about him)
            stories[:] = [st_ for st_ in stories if not (st_["kind"] == "Trade talk" and st_.get("sub") ==
                                                         "Trading block" and k in st_["players"])]
            add(WEIGHTS["trade_talk"] * db.importance(k) * (1.3 if b.get("fa") else 1), "Trade talk",
                _pick(f"{k}{today // 7}tt", f"{last(k)} on the {db.city(t)} trading block",
                      f"{db.club(t)} shopping {last(k)}", f"{last(k)} could be on the move",
                      f"{db.club(t)} listening on {last(k)}", f"Will the {db.club(t)} deal {last(k)}?", f"{last(k)} drawing trade interest"),
                body, today, [t] + b["fits"][:2], [k])
    # the box scores' big days: a hitter's or a pitcher's game worth a headline of its own (the last few days)
    recent = max((g["day"] for g in played), default=0) - 3
    big_shapes = set()  # (the headline shapes used: "Two homers, five RBI for #" once)
    big_bodies = []  # (which way each body was said: the next one another way)

    def rotate(seed_, *opts):
        start = opts.index(_pick(seed_, *opts))
        for j in range(len(opts)):
            i_ = (start + j) % len(opts)
            if (len(opts), i_) not in big_bodies[-(len(opts) - 1):]:
                big_bodies.append((len(opts), i_))
                return opts[i_]
        return opts[start]

    def fresh(seed_, name_, *opts):
        """the first of opts (from the seed's) not shaped like one used already"""
        n_ = len(opts)
        start = opts.index(_pick(seed_, *opts))
        for j in range(n_):
            o = opts[(start + j) % n_]
            sh = re.sub(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d+)\b", "#",
                        o.replace(name_, "@"))
            if sh not in big_shapes:
                big_shapes.add(sh)
                return o
        return opts[start]
    big_n = len(stories)
    by_key = {game_key(x_): x_ for x_ in played}
    for key_, bx in (save.get("box") or {}).items():
        d_, h_, a_ = key_[:3]
        if d_ < recent:
            continue
        g = by_key.get(key_)
        if not g:
            continue
        won = h_ if g["hr"] > g["ar"] else a_
        ms_ = [m_ for m_ in bx.get("moments") or [] if m_.get("batter")]
        if ms_:  # (the plays the Launcher saw: a walk-off hit, a grand slam)
            import articles05 as A5
            lost_ = a_ if won == h_ else h_
            hi, lo = max(g["hr"], g["ar"]), min(g["hr"], g["ar"])
            for m_ in ms_:
                if m_.get("what") == "hr" and m_.get("rbi") == 4:
                    t_ = h_ if m_["side"] == 0 else a_
                    k, L, C = m_["batter"], last(m_["batter"]), db.club(t_)
                    head = fresh(f"{k}{d_}gs", L, f"{L}'s grand slam powers {C}" if t_ == won else
                                 f"{L} hits a grand slam in {C} loss", f"Grand slam for {L}")
                    body = (f"{who(k, False)} hit a grand slam in the {A5.inning(m_['inn'] + 1)}" +
                            (f", and the {C} beat the {db.club(lost_ if t_ == won else won)} {hi}-{lo}." if t_ == won
                             else f", but the {C} lost {hi}-{lo}."))
                    add(1.3, "Big game", head, body, d_, [h_, a_], [k])
        for t, rows in bx["bat"].items():
            other = a_ if t == h_ else h_
            for r in rows:
                k, ab, r_, h, rbi, hr = r[:6]
                d2, d3, sb = (r[8], r[9], r[10]) if len(r) > 10 else (0, 0, 0)
                cycle = len(r) > 10 and hr and d2 and d3 and h - d2 - d3 - hr >= 1
                pitcher_hr = hr and db.pos(k) in ("RHP", "LHP")
                big = hr >= 3 or (hr >= 2 and rbi >= 4) or rbi >= 6 or h >= 5 or cycle or sb >= 4 or \
                    (pitcher_hr and (hr >= 2 or rbi >= 3))
                if not big:
                    continue
                if cycle or hr >= 4 or h >= 6 or sb >= 4 or pitcher_hr:
                    L = last(k)
                    C, O = db.club(t), db.club(other)
                    hi, lo = max(g["hr"], g["ar"]), min(g["hr"], g["ar"])
                    res_ = (f"in {_an(hi)} {hi}-{lo} {C} win over the {O}" if t == won else
                            f"in {_an(hi)} {hi}-{lo} loss to the {O}")
                    who_ = who(k, False)
                    if cycle:
                        head = fresh(f"{k}{d_}cy", L, f"{L} hits for the cycle", f"{L} completes the cycle",
                                     f"Cycle for {L}")
                        body = (f"{who_} hit for the cycle, going {h}-for-{ab}" +
                                (f" with {_num(rbi)} RBI" if rbi > 1 else "") + f", {res_}.")
                        w_ = 2.6
                    elif hr >= 4:
                        head = fresh(f"{k}{d_}h4", L, f"{L} hits {_num(hr)} home runs", f"{_num(hr).capitalize()} "
                                     f"homers for {L}", f"{L}'s historic game: {_num(hr)} home runs")
                        body = f"{who_} homered {_num(hr)} times and drove in {_num(rbi)}, {res_}."
                        w_ = 2.6
                    elif h >= 6:
                        head = fresh(f"{k}{d_}h6", L, f"{L} collects {_num(h)} hits", f"{_num(h).capitalize()} hits "
                                     f"for {L}")
                        body = f"{who_} went {h}-for-{ab}" + (f" with {_num(rbi)} RBI" if rbi > 1 else "") + \
                            f", {res_}."
                        w_ = 1.8
                    elif sb >= 4:
                        head = fresh(f"{k}{d_}sb", L, f"{L} steals {_num(sb)} bases", f"{L} runs wild on "
                                     f"{db.city(other)}")
                        body = f"{who_} stole {_num(sb)} bases, {res_}."
                        w_ = 1.2
                    else:
                        head = fresh(f"{k}{d_}ph", L, f"{L} helps himself at the plate",
                                     f"{L} pitches in with the bat" if hr == 1 else f"{L} homers twice from the mound",
                                     f"Pitcher {L} goes deep")
                        body = (f"{who_}, a pitcher, homered" + (f" twice" if hr == 2 else "") +
                                (f" and drove in {_num(rbi)}" if rbi > 1 else "") + f", {res_}.")
                        w_ = 1.3
                    add(w_, "Big game", head, body, d_, [t, other], [k])
                    continue
                hi, lo = max(g["hr"], g["ar"]), min(g["hr"], g["ar"])
                sc = f"{hi}-{lo}"
                C, O = db.club(t), db.club(other)
                L = last(k)
                head = fresh(f"{k}{d_}big", last(k),
                             *([f"{L} hits three homers", f"{L}'s three-homer game", f"{L} goes deep three times",
                                f"Three homers for {L}"] if hr >= 3 else []),
                             *([f"{L} homers twice, drives in {_num(rbi)}",
                                f"{L}'s two homers power {C}" if t == won else f"{L} homers twice in {C} loss",
                                f"{L} goes deep twice" + (f" as {C} top {db.city(other)}" if t == won else ""),
                                f"Two homers, {_num(rbi)} RBI for {L}"] if hr == 2 and rbi >= 4 else []),
                             *([f"{L} drives in {_num(rbi)}", f"{L} piles up {_num(rbi)} RBI",
                                f"{L} knocks in {_num(rbi)}" + (f" for {C}" if t == won else "")]
                               if rbi >= 6 else []),
                             *([f"{L} collects {_num(h)} hits", f"{_num(h).capitalize()} hits for {L}",
                                f"{L}'s {_num(h)}-hit day" + (f" lifts {C}" if t == won else "")]
                               if h >= 5 else []))
                poss_ = f"the {C}'" if C.endswith(("s", "Sox")) else f"the {C}'s"
                stuff = ([f"{_num(hr)} home run{'s' if hr != 1 else ''}"] if hr else []) + \
                    ([f"{_num(rbi)} RBI" if rbi != 1 else "an RBI"] if rbi else [])
                line_ = f"{h}-for-{ab}" + (" with " + " and ".join(stuff) if stuff else "")
                who_ = who(k, False)
                if t == won:
                    body = rotate(f"{k}{d_}bb",
                                 f"{who_} went {line_} in {poss_} {sc} win over the {O}.",
                                 f"{who_} went {line_} as the {C} beat the {O}, {sc}.",
                                 f"The {C} beat the {O} {sc} behind {who_}, who went {line_}.",
                                 f"{who_} was {line_}, and the {C} beat the {O} {sc}.")
                else:
                    body = rotate(f"{k}{d_}bb",
                                 f"{who_} went {line_}, but the {C} lost to the {O}, {sc}.",
                                 f"{who_} went {line_} in {poss_} {sc} loss to the {O}.",
                                 f"Even {who_}'s {line_} day wasn't enough; the {O} beat the {C}, {sc}."
                                 .replace(f"{line_} day", f"{h}-for-{ab} day"),
                                 f"{who_} did all he could, going {line_}, but the {O} won {sc}.")
                add(0.9 + 0.3 * (hr + rbi / 3), "Big game", head, body, d_, [t, other], [k])
        for t, rows in bx["pit"].items():
            other = a_ if t == h_ else h_
            for r in rows:
                k, outs, h, runs, er, bb, so = r[:7]
                if db.pos(k) not in ("", "RHP", "LHP") and outs:  # (a position player on the mound)
                    pw_ = POS_NAME.get(db.pos(k), "position player")
                    ins_ = f"{_num(outs // 3) if not outs % 3 else str(outs // 3) + ' ' + str(outs % 3) + '/3'} " \
                           f"inning{'s' if outs != 3 else ''}"
                    gone_ = abs(g["hr"] - g["ar"]) >= 6
                    add(0.7, "Big game", fresh(f"{k}{d_}pp", last(k), f"{last(k)} takes the mound",
                                               f"{pw_.capitalize()} {last(k)} pitches"),
                        (f"With the game out of hand, the {db.club(t)} sent {pw_} {who(k, False)} to the mound for "
                         f"{ins_}" if gone_ else f"The {db.club(t)} used {pw_} {who(k, False)} on the mound for "
                         f"{ins_}") + ((f"; he didn't allow a run." if not (runs if runs is not None else er)
                                        else f"; he gave up {_num(runs if runs is not None else er)} run"
                                        f"{'s' if (runs if runs is not None else er) != 1 else ''}.")),
                        d_, [t, other], [k])
                    continue
                runs_ = runs if runs is not None else er
                cg_sho = outs >= 27 and runs_ == 0
                big = so >= 12 or cg_sho or (outs >= 27 and h is not None and h <= 3)
                if not big:
                    continue
                head = fresh(f"{k}{d_}pit", last(k),
                             *([f"{last(k)} blanks {db.city(other)}", f"{last(k)} throws a shutout",
                                f"{last(k)} goes the distance in a shutout", f"{last(k)} shuts down {db.city(other)}",
                                f"Nine scoreless from {last(k)}"] if cg_sho else []),
                             *([f"{last(k)} strikes out {_num(so)}", f"{last(k)} fans {_num(so)}",
                                f"{_num(so).capitalize()} strikeouts for {last(k)}",
                                f"{last(k)} overpowers {db.city(other)}" if (runs if runs is not None else er) <= 2
                                else f"{last(k)} piles up {_num(so)} strikeouts"] if so >= 12 else []),
                             *([f"{last(k)} allows {_num(h)} hit{'s' if h != 1 else ''} in a complete game"]
                               if outs >= 27 and h is not None and h <= 3 else []))
                inn_ = _num(outs // 3) if not outs % 3 else f"{outs // 3} {outs % 3}/3"
                hits_ = "" if h is None else f"{_num(h)} hit{'s' if h != 1 else ''}"
                O, C = db.club(other), db.club(t)
                won_ = t == (h_ if g["hr"] > g["ar"] else a_)
                hi, lo = max(g["hr"], g["ar"]), min(g["hr"], g["ar"])
                who_ = who(k, False)
                ks_ = "" if so < 5 else _pick(f"{k}{d_}pk", f", striking out {_num(so)}", f" and struck out {_num(so)}"
                                              if cg_sho else f", striking out {_num(so)}", f", with {_num(so)} strikeouts", f", fanning {_num(so)}", f" with {_num(so)} strikeouts", f" and fanned {_num(so)}" if cg_sho else f", fanning {_num(so)}")
                if cg_sho:
                    body = rotate(f"{k}{d_}pb", f"{who_} shut out the {O}" + (f" on {hits_}" if hits_ else "") + ks_ + ".",
                                 f"{who_} went the distance in {_an(hi)} {hi}-0 shutout of the {O}" +
                                 (f", allowing {hits_}" if hits_ else "") + ks_.replace(" and struck", ", striking").replace(" and fanned", ", fanning")
                                 .replace("struck out", "striking out") + ".",
                                 f"{who_} blanked the {O}" + (f" on {hits_}" if hits_ else "") + ks_ +
                                 ("," if ks_ else "") + f" as the {C} won {hi}-0.")
                elif outs >= 27:
                    body = (f"{who_} went the distance against the {O}, allowing {_num(runs_)} "
                            f"run{'s' if runs_ != 1 else ''}" + (f" on {hits_}" if hits_ else "") +
                            ks_.replace(" and struck", ", striking").replace(" and fanned", ", fanning").replace("struck out", "striking out") +
                            ("." if not won_ else f", in {_an(hi)} {hi}-{lo} win."))
                else:
                    body = (f"{who_} struck out {_num(so)} in {inn_} innings against the {O}, allowing "
                            f"{_num(runs_) if runs_ else 'no'} run{'s' if runs_ != 1 else ''}" +
                            (f" on {hits_}" if hits_ else "") + ("." if not won_ else _pick(
                                f"{k}{d_}pw", f", as the {C} won {hi}-{lo}.", f", in {_an(hi)} {hi}-{lo} {C} win.", f"; the {C} won {hi}-{lo}.", f", and the {C} won {hi}-{lo}.", f" in the {C}' {hi}-{lo} win." if C.endswith(("s", "Sox")) else f" in the {C}'s {hi}-{lo} win.", ".")))
                    if not won_:
                        body = body[:-1] + f", but the {C} lost {hi}-{lo}."
                add(1.0 + 0.1 * so + (0.8 if cg_sho else 0), "Big game", head, body, d_, [t, other], [k])
    for st_ in stories[big_n:]:  # (a big game counts for more in a race, and most in the postseason)
        if st_["kind"] != "Big game":
            continue
        t1, t2 = st_["raw_teams"][:2]
        st_.setdefault("game", next((g_ for g_ in played if g_["day"] == st_["day"] and {g_["home"], g_["away"]} ==
                                     {t1, t2}), None))
        st_["score"] *= max(contention(t1), contention(t2))
        if postseason:
            sr = next((z for z in series_all if {z["top"], z["other"]} == {t1, t2}), None)
            if sr:
                n_ = sum(1 for g_ in sr["games"] if g_["played"] and g_["day"] <= st_["day"])
                where_ = f"Game {n_} of the {sr['name']}" if n_ else f"the {sr['name']}"
                st_["body"] = st_["body"][:-1] + f" in {where_}." if st_["body"].endswith(".") else st_["body"]
                st_["score"] *= 1.4
    stories.sort(key=lambda s: -s["score"])
    near, reached = milestones(save, db, stats)
    lists = all_time(save, db)
    climb = climbing(save, db, lists)
    prev_car = (save.get("prev") or {}).get("careers")
    if prev_car and last_day:  # marks passed since the previous edition (the newest earlier backup): news today
        for k, t, label, m in reached:
            side, stat, _, marks, _ = next(x_ for x_ in MILESTONES if x_[2] == label)
            if prev_car[side].get(k, {}).get(stat, 0) < m:
                at = milestone_game(save, k, t, side, stat, prev_car[side].get(k, {}).get(stat, 0), m)
                when_ = ""
                if at:
                    g_, opp_ = at
                    d_ = day(g_["day"])
                    when_ = _pick(f"{k}{m}mg", f" It came {d_.strftime('%A')} against the {db.club(opp_)}.",
                                  f" He got there {d_.strftime('%A')}, {'at home' if g_['home'] == t else 'on the road'} "
                                  f"against the {db.club(opp_)}.", f" The {_ordinal_word(m, label)} came against the "
                                  f"{db.club(opp_)} on {AP_MONTHS[d_.month - 1]} {d_.day}.", f" It came {d_.strftime('%A')} against the {db.club(opp_)}, {'at home' if g_['home'] == t else 'on the road'}.",
                                  f" The milestone game: {d_.strftime('%A')}, against the {db.club(opp_)}.",
                                  f" He reached it against the {db.club(opp_)} on {d_.strftime('%A')}.")
                add((0.6 + m / marks[-1]) * WEIGHTS["milestone"], "Milestone", f"{last(k)} reaches {m:,} {label}",
                    f"{who(k)} of the {db.full(t)} reached {m:,} career {label}." + when_, last_day, [t], [k])
                stories[-1]["milestone"] = dict(player=k, team=t, side=side, stat=stat, label=label, mark=m)
        # a retired great passed on an all-time list since the previous edition
        on = {k: db.franchises[i] for i, ks in save["rosters"].items() if i < len(db.franchises) for k in ks}
        for side, stat, label, marks, _ in MILESTONES:
            rows = lists.get(label, [])
            for k, c in (save.get("careers") or {}).get(side, {}).items():
                was, now = prev_car[side].get(k, {}).get(stat, 0), c[stat]
                passed = [r for r in rows if r[2] is None and was <= r[0] < now]
                if not passed or k not in on:
                    continue
                top = max(passed, key=lambda r: r[0])
                rank = all_time_rank(rows, now)
                add((0.5 + (ALL_TIME_MOST - rank) / ALL_TIME_MOST) * WEIGHTS["milestone"], "Milestone",
                    f"{last(k)} passes {top[1]} on the all-time {list_name(label)} list",
                    f"{who(k)} of the {db.full(on[k])} has {now:,} career {label}, past {top[1]}'s {top[0]:,}: "
                    f"{_inning(rank)} all-time.", last_day, [on[k]], [k])
                stories[-1]["milestone"] = dict(player=k, team=on[k], side=side, stat=stat, label=label,
                                                passed=top[1])
        stories.sort(key=lambda s_: -s_["score"])
    ours_races = awards(save, db, stats, archived_norms(save, db)) if stats else {}
    # the races as the game decides them (its MVP Inbox, its League News, the winners); the older ranking only when
    # the game's can't be worked out
    gscores = game_scores(save, db, stats, season_len, award_full_season(db.root)) if stats else {}
    award_races = game_awards(save, db, stats, gscores, day(today) if today else
                              datetime.date(stats["year"], 7, 1)) if gscores else {}
    award_races = award_races or ours_races
    as_window = all_star_window(save, all_star) if stats else None
    as_votes = all_star_votes(gscores) if as_window and today and as_window[0] <= today < as_window[1] else {}
    if as_votes:  # the All-Star vote, a story a week: your club's players in it, else the leaders
        user_ = save["user"]
        slots_ = dict(AS_SLOTS)
        pos_word = {"C": "catcher", "1B": "first base", "2B": "second base", "3B": "third base", "SS": "shortstop",
                    "OF": "the outfield", "SP": "starting pitcher", "RP": "relief"}
        mine_ = [(lgi, pos, i, k) for lgi, by in as_votes.items() for pos, rows in by.items()
                 for i, (k, t, _) in enumerate(rows) if t == user_ and i < slots_[pos] + 2]
        sd_ = f"{today // 7}asv"
        lines_ = []
        for lgi, by in as_votes.items():
            lead_ = [f"{pos} {last(rows[0][0])}" for pos, rows in by.items() if rows and pos not in ("SP", "RP")]
            lines_.append(f"{('AL', 'NL')[lgi]}: {', '.join(lead_)}.")
        body_ = "Leading the vote at each position, " + " ".join(lines_)
        if mine_:
            ins = [(pos, i, k) for _, pos, i, k in mine_ if i < slots_[pos]]
            bub = [(pos, i, k) for _, pos, i, k in mine_ if i >= slots_[pos]]
            bits_ = [f"{last(k)} is in at {pos} ({_inning(i + 1)})" for pos, i, k in ins] + \
                    [f"{last(k)} is next in line at {pos}" if i == slots_[pos] else
                     f"{last(k)} is two spots out at {pos}" for pos, i, k in bub]
            body_ += f" The {db.club(user_)}: {'; '.join(bits_)}."
            pos, i, k = (ins or bub)[0]
            head_ = (_pick(sd_, f"{last(k)} in line for the All-Star team", f"All-Star vote: {last(k)} in at {pos}",
                           f"{last(k)} headed for the All-Star Game") if ins else
                     _pick(sd_, f"{last(k)} on the All-Star bubble", f"All-Star vote: {last(k)} just out at {pos}",
                           f"{last(k)} needs a push for the All-Star team"))
            tm_ = [user_]
            pl_ = [k]
        else:
            lgi, by = next(iter(as_votes.items()))
            k, t, _ = by["C"][0] if by.get("C") else next(r[0] for r in by.values() if r)
            head_ = _pick(sd_, "All-Star vote: the leaders so far", "Who's in line for the All-Star Game",
                          "The All-Star vote takes shape")
            tm_, pl_ = [t], [k]
        add(WEIGHTS["all_star_vote"], "All-Star vote", head_, body_, today, tm_, pl_)
    pace = [] if postseason else on_pace(stats, season_len)
    week = None if postseason else players_of_week(save, db, stats)
    if week:
        span = "of the week" if week["days"] <= 8 else f"since {week['since'].month}/{week['since'].day}"
        for lgi, best in week["leagues"].items():
            if "hitter" not in best:
                continue
            k, t, line = best["hitter"]
            body = f"{who(k)} ({db.club(t)}) went {line}."
            before_ = [h_ for h_ in (save.get("ledger") or {}).get("honors") or [] if h_["kind"] == "week" and
                       h_.get("hitter") == k and day(int(h_["until"])).year == day(today).year and
                       int(h_["until"]) < today - 2]
            if before_ and span == "of the week":
                body += f" It's his {ORD_WORDS[len(before_) + 1]} Player of the Week honor this season."
            if "pitcher" in best:
                k2, t2, line2 = best["pitcher"]
                body += f" On the mound, {who(k2)} ({db.club(t2)}): {line2}."
            names_ = last(k) + (f", {last(best['pitcher'][0])}" if "pitcher" in best else "")
            what = (f"players of the week" if span == "of the week" else f"best {span}") if "pitcher" in best else \
                (f"player of the week" if span == "of the week" else f"best {span}")
            add(WEIGHTS["week"], "Players of the week", f"{names_} the {('AL', 'NL')[lgi]}'s {what}", body,
                today, [t] + ([best["pitcher"][1]] if "pitcher" in best else []),
                [k] + ([best["pitcher"][0]] if "pitcher" in best else []))
    month = None if postseason else players_of_month(save, db, stats)
    if month:
        mname = datetime.date(2000, month["month"], 1).strftime("%B")
        for lgi, best in month["leagues"].items():
            if "hitter" not in best:
                continue
            k, t, line = best["hitter"]
            body = _pick(f"{k}{month['month']}mo", f"{who(k)} ({db.club(t)}) went {line} in {mname}.",
                         f"{who(k)} ({db.club(t)}) owned {mname}: {line}.",
                         f"{mname} belonged to {who(k)} ({db.club(t)}): {line}.",
                         f"{who(k)} ({db.club(t)}) put together a big {mname}, going {line}.",
                         f"The best of {mname}: {who(k)} ({db.club(t)}), {line}.",
                         f"{who(k)} ({db.club(t)}) did it all in {mname}: {line}.")
            if "pitcher" in best:
                k2, t2, line2 = best["pitcher"]
                body += f" The pitcher of the month: {who(k2)} ({db.club(t2)}), {line2}."
            heads_ = [f"{last(k)} named {('AL', 'NL')[lgi]} Player of the Month",
                      f"{last(k)}'s big {mname} earns {('AL', 'NL')[lgi]} honors"]
            if "pitcher" in best:
                heads_.append(f"{last(k)}, {last(best['pitcher'][0])} the {('AL', 'NL')[lgi]}'s best of {mname}")
            add(WEIGHTS["week"] * 1.3, "Players of the month", _pick(f"{k}{month['month']}moh", *heads_), body,
                today, [t] + ([best["pitcher"][1]] if "pitcher" in best else []),
                [k] + ([best["pitcher"][0]] if "pitcher" in best else []))
    if postseason and stats and stats.get("final") and award_races:  # the season's over: the awards, a league at a time
        first = min((g["day"] for g in save["games"]), default=today)
        for lgi, races in award_races.items():
            got = {prize: races.get(prize, [None])[0] for prize in ("MVP", "Cy Young", "Rookie")}
            if not got["MVP"]:
                continue
            lgn = ("AL", "NL")[lgi]
            parts = [f"{prize if prize != 'Rookie' else 'Rookie of the Year'}: {who(k)} ({db.club(t)})"
                     for prize, (k, t, _) in ((p_, got[p_]) for p_ in got if got[p_])]
            k, t, why = got["MVP"]
            add(WEIGHTS["award_won"], "Awards", f"{last(k)} named {lgn} MVP",
                ". ".join(parts) + f". {last(k)}'s season: {why}." + award_note(k, "MVP"), max(0, first - 1),
                [t] + [x[1] for x in got.values() if x], [k])
    for k, t, label, now_, p162, pseason in pace[:2]:  # the two most remarkable, as news
        g_ = stats["games"].get(t, 0)
        # (the season's own pace up front; the 162-game pace only beside it)
        sd_ = f"{k}{label}{today // 7}pc"
        head = _pick(sd_, f"{last(k)} on pace for {pseason} {label}", f"{last(k)} tracking toward {pseason} {label}",
                     f"{last(k)}'s {label} pace: {pseason}", f"{pseason} {label}? {last(k)} is on track", f"{last(k)} headed for {pseason} {label}",
                     f"{last(k)} on a {pseason}-{PACE_ONE.get(label, label)} pace")
        body = (_pick(sd_ + "b", f"{who(k)} of the {db.full(t)} has {now_} {label} in {g_} games, on pace for {pseason}",
                      f"With {now_} {label} in {g_} games, {who(k)} of the {db.full(t)} is on pace for {pseason}",
                      f"{who(k)} ({db.club(t)}) is up to {now_} {label} after {g_} games, a pace for {pseason}",
                      f"At {now_} {label} in {g_} games, {who(k)} of the {db.full(t)} is on pace for {pseason}",
                      f"{who(k)} of the {db.full(t)} is on track for {pseason} {label}, with {now_} in {g_} games",
                      f"At this rate, {who(k)} ({db.club(t)}) finishes with {pseason} {label}; he has {now_} in {g_} games")
                + (f" this season. Over 162 games, that's {_an(p162)} {p162}-{PACE_ONE.get(label, label)} pace."
                   if season_len != 162 else "."))
        add(WEIGHTS["on_pace"] * p162 / next(m for _, st, lb, m in PACE if lb == label), "On pace", head, body,
            today, [t], [k])
    off = offseason(save, db, stats, day(today) if today else DAY0)
    if race and race["stretch"] and stats and not postseason:
        # the stretch run's player stories: who leads the award races, and the free agents to be having a big year
        over = not any(race["left"].values())
        for lgi, races in award_races.items():
            for prize in ("MVP", "Cy Young"):
                rows = races.get(prize) or []
                if len(rows) < 2:
                    continue
                (k, t, why), (k2, t2, _) = rows[0], rows[1]
                lgn = ("AL", "NL")[lgi]
                sd_ = f"{k}{prize}{today // 7}ar"
                head = (_pick(sd_, f"{last(k)} the favorite for the {lgn} {prize}", f"{lgn} {prize}: {last(k)} the one "
                              "to beat", f"{last(k)} the {lgn} {prize} frontrunner", f"{last(k)} in line for {lgn} {prize}",
                              f"{lgn} {prize} looks like {last(k)}'s", f"{last(k)} has the {lgn} {prize} lead") if over else
                        _pick(sd_, f"{last(k)} leads the {lgn} {prize} race", f"{last(k)} out front in the {lgn} {prize} "
                              "race", f"{lgn} {prize} watch: {last(k)} on top", f"{last(k)} the {lgn} {prize} favorite", f"{last(k)} sets the {lgn} {prize} pace",
                              f"{last(k)} ahead in {lgn} {prize} chase"))
                mo_ = [h_ for h_ in (save.get("ledger") or {}).get("honors") or [] if h_["kind"] == "month" and
                       str(h_["until"]).startswith(str((stats or {}).get("year"))) and k in (h_.get("hitter"), h_.get("pitcher"))]
                hon_ = ""
                if mo_:
                    ms_ = [datetime.date(2000, int(str(h_["until"])[5:7]), 1).strftime("%B") for h_ in mo_]
                    hon_ = (f" He was the {lgn}'s {'pitcher' if k == mo_[0].get('pitcher') else 'player'} of the month "
                            f"for {' and '.join(ms_)}.")
                add(WEIGHTS["award_race"], "Award race", head,
                    _pick(sd_ + "b", f"{who(k)} of the {db.full(t)}: {why}. {who(k2, False)} ({db.club(t2)}) is next.",
                          f"{who(k)} of the {db.full(t)} sets the pace ({why}), with {who(k2, False)} "
                          f"({db.club(t2)}) his closest challenger.",
                          f"Out front: {who(k)} of the {db.full(t)} ({why}). Chasing him: {who(k2, False)} ({db.club(t2)}).",
                          f"{who(k)} ({db.club(t)}) leads the way: {why}. {who(k2, False)} of the {db.club(t2)} is closest.",
                          f"It's {who(k)}'s race to lose ({db.club(t)}; {why}), with {who(k2, False)} ({db.club(t2)}) "
                          "in second.") + hon_, today, [t], [k])
        contract = []
        for k, x in list(stats["bat"].items()) + list(stats["pit"].items()):
            if k not in team_of or db.org_of.get(team_of[k], team_of[k]) not in rec:
                continue
            pay, years = save.get("contracts", {}).get(k, (db.salary(k), 0))
            if not free_agent_to_be(save, db, k, years):
                continue
            g_ = stats["games"].get(x.team, 0) or 1
            if "ab" in x and x["ab"] >= 2.7 * g_:
                o = obp(x) + slg(x)
                if o < 0.83:
                    continue
                line = f"{rate3(x['h'] / x['ab'])}/{rate3(obp(x))}/{rate3(slg(x))}, {x['hr']} HR, {x['rbi']} RBI"
                good = o / 0.75
            elif "outs" in x and (x["outs"] >= g_ or (x["sv"] >= max(5, 0.15 * g_) and x["outs"] >= 0.4 * g_)):
                era = 27 * x["er"] / max(x["outs"], 1)
                if era > 3.6:
                    continue
                line = (f"{x['sv']} saves, {era:.2f} ERA" if x["sv"] >= 5 else
                        f"{x['w']}-{x['l']}, {era:.2f} ERA")
                good = 4.3 / max(era, 1.0)
            else:
                continue
            contract.append((db.importance(k) * good, k, team_of[k], line))
        for score, k, t, line in sorted(contract, key=lambda z: -z[0])[:2]:
            sd_ = f"{k}{today // 7}cy"
            add(WEIGHTS["contract_year"] * score, "Contract year",
                _pick(sd_, f"{last(k)} playing for a contract", f"{last(k)} picks a good year to shine",
                      f"{last(k)}'s walk year is going well", f"{last(k)} raising his price", f"{last(k)} making his case for a big contract",
                      f"Free agent to be {last(k)} is cashing in"),
                _pick(sd_ + "b", f"{who(k)} of the {db.full(t)}, a free agent this winter, is at {line}.",
                      f"{who(k)} ({db.club(t)}) can be a free agent after the season, and he's at {line}.",
                      f"A free agent to be, {who(k)} of the {db.full(t)} is at {line}.",
                      f"{who(k)} ({db.club(t)}) is headed for free agency, and he's at {line}.",
                      f"With free agency coming, {who(k)} of the {db.full(t)} is at {line}.",
                      f"{who(k)} of the {db.full(t)} can test the market this winter; he's at {line}."), today, [t], [k])
        stories.sort(key=lambda s_: -s_["score"])
    # the articles: the longer stories behind the headlines, each its own page (articles05), and the headlines of
    # the ones with no story of their own (the deadline's winners and losers, the free agent board ...)
    days = recaps(save["games"], db, save["user"], postseason)
    import articles05
    for _, rcs_ in days:  # (a walk-off the Launcher saw: the recap names who won it, in its own story, not a new one)
        for rc_ in rcs_:
            g_ = rc_["game"]
            bx_ = (save.get("box") or {}).get(game_key(g_))
            kp_ = articles05.key_plays(None, bx_, g_, rc_["win"], rc_["lose"]) if bx_ else []
            if kp_ and kp_[0]["kind"] == "walkoff":
                m_ = kp_[0]["m"]
                L_, w_ = last(m_["batter"]), kp_[0]["words"]
                parts_ = re.split(r"(?<!\bSt)(?<!\b[A-Z])\. ", rc_["body"].rstrip(), maxsplit=1)
                rc_["body"] = parts_[0].rstrip(".") + ". " + (_pick(f"{m_['batter']}{g_['day']}wo",
                                                                   f"{names.get(m_['batter']) or db.name(m_['batter'])}'s {w_} won it.",
                                                                   f"{L_}'s {w_} ended it.", f"{L_} ended it with {_an(w_)} {w_}.", f"It ended on {L_}'s {w_}.",
                                                                   f"The {w_} that won it came from {L_}.",
                                                                   f"{L_} won it with {_an(w_)} {w_}.") if w_ else
                                                             f"{L_} drove in the winning run.") + \
                    (" " + parts_[1] if len(parts_) > 1 else "")
                if m_["what"] == "hr":
                    rc_["head"] = _pick(f"{m_['batter']}{g_['day']}wh", f"{L_}'s walk-off homer lifts {db.club(rc_['win'])}",
                                        f"{L_} homers to end it", f"{L_}'s homer wins it for {db.club(rc_['win'])}", f"{L_} walks it off with a homer",
                                        f"{L_} sends {db.club(rc_['win'])} home winners", f"Walk-off homer by {L_}")
    actx = dict(
        db=db, stats=stats, rec=rec, leader_gb=leader_gb, wildcard=wildcard, today=today, postseason=postseason,
        series_all=series_all, race=race, off=off, user=save["user"], days=days, stories=stories,
        norms=archived_norms(save, db), playoff_clubs=in_playoffs, box=save.get("box") or {}, odds=odds,
        awards=award_races, all_star=all_star, deadline=watch, month=month, week=week, all_time=lists,
        divisions=divisions, last_day=last_day)
    articles = articles05.build(save, actx, add)
    try:
        machine = articles05.trade_machine(actx["ctx"], actx)
    except Exception:  # (the trade machine is extra: a page without it rather than no paper)
        machine = None
    try:
        club_moves = articles05.club_moves(actx["ctx"], actx)
    except Exception:  # (the same for the team pages' defining moves)
        club_moves = {}
    stories.sort(key=lambda s_: -s_["score"])  # (the stories added above since the last sort)
    # one game, one headline: when a game has several stories (a rout, a cycle, a shutout ...), the biggest leads and
    # the rest drop well down (still in the news, under their own heads)
    best_of = {}
    for st_ in stories:
        g_ = st_.get("game")
        if g_ is not None and st_["kind"] in ("Big game", "No-hitter", "Marathon", "Rout"):
            if id(g_) not in best_of or st_["score"] > best_of[id(g_)]["score"]:
                best_of[id(g_)] = st_
    for st_ in stories:
        g_ = st_.get("game")
        if g_ is not None and st_["kind"] in ("Big game", "No-hitter", "Marathon", "Rout") and best_of.get(id(g_)) is not st_:
            st_["score"] *= 0.35
    stories.sort(key=lambda s_: -s_["score"])
    headlines = _spread(stories, recent=today - 10)
    results = [g for g in played if g["day"] == last_day] if last_day else []
    tomorrow = [g for g in upcoming if g["day"] == next_day] if next_day else []
    probables = probable_pitchers(save, save.get("box") or {}, upcoming[:200], hurt_keys)
    prob_line = {}  # (each probable starter's season line: "8-5, 3.45")
    for pr in probables.values():
        for k in pr.values():
            st_ = (stats or {}).get("pit", {}).get(k)
            if st_ and st_.get("outs"):
                prob_line[k] = f"{st_.get('w', 0)}-{st_.get('l', 0)}, {27 * st_['er'] / st_['outs']:.2f}"

    def matchup(g):
        a, h = g["away"], g["home"]
        both = (pct(a) + pct(h)) / 2
        rival = db.teams[a].get(5) == db.teams[h].get(5)
        close = abs(leader_gb.get(a, 0) - leader_gb.get(h, 0)) <= 3
        return both + (0.15 if rival and close else 0) + (0.2 if mine(a, h) else 0)
    tomorrow.sort(key=lambda g: -matchup(g))
    # (one possessive style for everything written: "Jones'", "Royals'", "Red Sox'")
    for st in stories:
        st["head"] = house_style(st["head"])
        if isinstance(st["body"], str):
            st["body"] = house_style(st["body"])
    for a in articles:
        a["head"], a["dek"] = house_style(a["head"]), house_style(a.get("dek", ""))
        a["blocks"] = [(b[0], house_style(b[1])) + tuple(b[2:]) if isinstance(b[1], str) else
                       (b[0], [house_style(i) if isinstance(i, str) else i for i in b[1]]) + tuple(b[2:])
                       if isinstance(b[1], list) else b for b in a["blocks"]]
    return dict(name=save["name"], kind=save["kind"], today=day(today) if today else None, box=save.get("box") or {},
                next_day=day(next_day) if next_day else None, divisions=divisions, wildcard=wildcard,
                results=results, upcoming=tomorrow, headlines=headlines, postseason=postseason,
                probables=probables, prob_line=prob_line,
                # big-league clubs' deals first, then the farm teams'
                milestones=(near, reached), all_time=lists, climbing=climb,
                trades=sorted((s for s in stories if s["kind"] == "Trade"), key=lambda s: -s["day"]),
                injuries=sorted((s for s in stories if s["kind"] == "Injury"),
                                key=lambda s: (not s["big_club"], -s["days"])),
                moves=sorted((s for s in stories if s["kind"] == "Roster move"), key=lambda s: -s["day"]),
                user=save["user"], games_played=games_played, db=db, deadline=watch, race=race, offseason=off,
                pace=pace, season_len=season_len, week=week, month=month,
                honors=list((save.get("ledger") or {}).get("honors") or []),
                archive=save.get("ledger"),
                playoff_clubs=in_playoffs,
                days=days, articles=articles, machine=machine, club_moves=club_moves,
                leaders=season_leaders(save, db, stats=stats), names=save["names"], contracts=save.get("contracts", {}),
                playoffs=playoffs(save, db),
                previews=series_previews(series_all, stats, db, save.get("regular")) if postseason else [],
                power=[] if postseason else power(save, db, stats),
                farm=farm_report(save, db, stats, day(today) if today else
                                 datetime.date(stats["year"] if stats else 2005, 7, 1)),
                awards=award_races, all_star_votes=as_votes,
                stats=stats, rosters=save["rosters"], games=save["games"], records=rec, stories=stories,
                norms=archived_norms(save, db),
                history=save["history"], team_of=team_of, careers=save.get("careers") or {})


def _out_for(days):
    if days <= 10:
        return f"{_num(days)} day{'s' if days != 1 else ''}"
    if days < 60:
        return f"about {_num(round(days / 7))} weeks"
    return f"about {_num(round(days / 30))} months"


def _teams_of_players(save, db):
    """Which team a player is with, as far as the news knows: the team he was traded or moved to, else his 2005
    team."""
    out = dict(db.team_of)
    for tr in sorted(save["trades"], key=lambda t: t["day"]):
        a, b = tr["sides"]
        for k in a["players"]:
            out[k] = b["team"]
        for k in b["players"]:
            out[k] = a["team"]
    for mv in sorted(save["moves"], key=lambda m: m["day"]):
        out[mv["player"]] = mv["team"]
    return out


def _spread(stories, most=12, per_team=2, recent=0, per_kind=3):
    """The front page: the best stories, no more than per_team about one club and per_kind of one kind (injuries,
    trades ...), your team's best of the last ten days always among the first five."""
    out, count, kinds = [], collections.Counter(), collections.Counter()
    for s in stories:
        if len(out) >= most:
            break
        if any(count[t] >= per_team for t in s["teams"]) or kinds[s["kind"]] >= per_kind:
            continue
        out.append(s)
        count.update(set(s["teams"]))
        kinds[s["kind"]] += 1
    mine = next((s for s in stories if s["mine"] and s["day"] >= recent), None)
    if mine and mine not in out[:5]:
        if mine in out:
            out.remove(mine)
        out.insert(min(4, len(out)), mine)
    return out


# ---- the games, written up ------------------------------------------------------------------------------------
NUMBERS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
ORDINAL = {10: "10th", 11: "11th", 12: "12th", 13: "13th"}


# ---- the stories for a top prospect called up and a veteran sent down (build's roster moves): here, so every
# wording can be tried (tests/test_move_wordings.py) -----------------------------------------------------------------
def _cap(t):
    return t[:1].upper() + t[1:]


def _poss(club):
    """ "Royals'", "Red Sox'" (a club's name is plural)"""
    return club + "'"


def form_text(line, pitcher, past=False):
    """(what he did, as words after "He was" / "after": "hitting .215 with 3 HR and 14 RBI in 52 games",
    "7-1 with a 1.98 ERA in 63 2/3 innings"; past: "hitting" / "going"), and how it went ("good", "poor", ""), or
    ("", "")"""
    if not line:
        return "", ""
    if pitcher:
        outs = line.get("outs", 0)
        if not outs:
            return "", ""
        era = 27 * line.get("er", 0) / outs
        ip_ = f"{outs // 3} {outs % 3}/3" if outs % 3 and outs > 3 else f"{outs // 3}" if outs % 3 == 0 else f"{outs % 3}/3"
        inn = "inning" if outs == 3 else "of an inning" if outs < 3 else "innings"
        sv = f" and {line['sv']} save{'s' if line['sv'] != 1 else ''}" if line.get("sv") else ""
        if line.get("w") or line.get("l"):
            t = f"{'going ' if past else ''}{line.get('w', 0)}-{line.get('l', 0)} with {_an(f"{era:.2f}")} {era:.2f} ERA{sv} in {ip_} {inn}"
        else:
            t = f"{'posting ' if past else 'carrying '}{_an(f"{era:.2f}")} {era:.2f} ERA{sv} in {ip_} {inn}"
        how = "good" if era < 3.5 and outs >= 60 else "poor" if era > 5.5 and outs >= 30 else ""
        return t, how
    ab = line.get("ab", 0)
    if not ab:
        return "", ""
    avg = line.get("h", 0) / ab
    t = (f"hitting {rate3(avg)} with {line.get('hr', 0)} HR and {line.get('rbi', 0)} RBI in "
         f"{line.get('g', 0)} game{'s' if line.get('g', 0) != 1 else ''}")
    how = "good" if ab >= 80 and (avg >= .285 or line.get("hr", 0) / ab >= .05) else \
        "poor" if ab >= 50 and avg < .220 else ""
    return t, how


def _md(d):
    """ "June 12" for a game day"""
    dt = day(d)
    return f"{dt.strftime('%B')} {dt.day}"


def closer_story(P, f):
    """(head, body) for a new closer: f has club, full, who/last (the new one), old_who/old_last (or None), where
    (what became of the old one: "setup", "middle relief", "the rotation", "long relief", "the disabled list",
    "gone", "" for a role no longer his), line (the new one's season, words after "He's"), old_line (the old one's),
    old_how ("poor" when he'd been struggling)"""
    c, L, w = f["club"], f["last"], f["who"]
    ol, ow = f.get("old_last"), f.get("old_who")
    heads = [f"{c} name {L} closer", f"{L} takes over as {c} closer", f"{L} gets the ninth for the {c}",
             f"New closer in {f.get('city') or c}: {L}", f"{c} hand {L} the closer's job"]
    if ol:
        heads += [f"{ol} out as {c} closer", f"{c} replace {ol} with {L} in the ninth", f"{L} in, {ol} out as {c} closer"]
    head = P("ch", *heads)
    body = P("cb", f"The {f['full']} have a new closer: {w}.", f"{w} is the {_poss(f['full'])} new closer.",
             f"The ninth inning belongs to {w} now: the {f['full']} made him their closer.",
             f"The {f['full']} gave the closer's job to {w}.")
    if ow:
        where = f.get("where") or ""
        gone = {"setup": f" {ow} moves to a setup role.", "middle relief": f" {ow} moves to middle relief.",
                "long relief": f" {ow} moves to long relief.", "the rotation": f" {ow} moves into the rotation.",
                "the disabled list": f" He takes over for {ow}, who's on the disabled list.",
                "gone": f" {ow}, the old closer, is no longer with the club."}.get(where, f" He takes over from {ow}.")
        body += gone
        if f.get("old_line") and f.get("old_how") == "poor":
            body += P("cp", f" {ol} had been {f['old_line']}.", f" {ol} was {f['old_line']} in the role.",
                      f" It hadn't gone well for {ol}: he was {f['old_line']}.")
    if f.get("line"):
        body += P("cl", f" {L} has been {f['line']} this season.", f" {L} comes in {f['line']}.",
                  f" This season {L} is {f['line']}.")
    return head, body


def block_story(P, f):
    """(head, body) for a player put on his club's trading block: f has club, full, who, last, line (his season,
    words after "He's been"), contract ((pay, years) or None), year, age"""
    c, L, w = f["club"], f["last"], f["who"]
    head = P("bh", f"{c} shopping {L}", f"{L} on the trading block", f"{c} put {L} on the block",
             f"{L} available in a trade", f"Trade talk: {c} listen on {L}", f"{c} open to dealing {L}")
    body = P("bb", f"The {f['full']} have put {w} on the trading block.",
             f"{w} is available: the {f['full']} put him on the trading block.",
             f"The {f['full']} are shopping {w}.", f"{w} is on the {_poss(f['full'])} trading block.",
             f"The {f['full']} are taking calls on {w}.")
    if f.get("line"):
        body += P("bl", f" He's been {f['line']} this season.", f" This season he's been {f['line']}.")
    con = f.get("contract")
    if con:
        pay, yrs = con
        body += (P("bc", f" He's signed through {f['year'] + yrs - 1} at {money(pay)} a year.",
                   f" He's owed {money(pay)} a year through {f['year'] + yrs - 1}.") if yrs > 1 else
                 P("bc", f" His {money(pay)} contract is up after the season.",
                   f" He's in the last year of his deal, at {money(pay)}."))
    why = f.get("unhappy") or []  # (his mood, as the game has it: "playing time", "contract")
    if why:
        body += P("bu", f" He hasn't been happy with his {' or his '.join(why)}.",
                  f" His {' and his '.join(why)} haven't sat well with him." if len(why) > 1 else
                  f" His {why[0]} hasn't sat well with him.",
                  f" He's been unhappy with his {' and his '.join(why)}.")
    if f.get("age") and f["age"] >= 33:
        rental = con and con[1] == 1  # (only a deal that's up after the season makes him a rental)
        body += P("ba", f" He's {f['age']}.", *((f" At {f['age']}, he may be a rental for a contender.",) if rental else
                                                 (f" He's {f['age']}, and the {c} may be ready to move on.",)))
    return head, body


def block_trade_line(P, f):
    """the sentence for a trade story when a player in it had been on his club's trading block: f has club, last,
    since (a game day)"""
    return P("bt", f" The {f['club']} had been shopping {f['last']} since {_md(f['since'])}.",
             f" {f['last']} had been on the {_poss(f['club'])} trading block since {_md(f['since'])}.",
             f" The {f['club']} had put {f['last']} on the block on {_md(f['since'])}.")


def il_history_line(P, f):
    """the injury story's sentence on his history: f has n (his trips to the list this season, this one counted if
    he's on it), on_list (False: a day-to-day injury, not a trip to the list), same (the day of an earlier trip this
    season or last for the same injury, or None), injury ("a pulled hamstring"). "" when there's nothing to say"""
    out = ""
    if f.get("on_list") is False and f.get("n", 0) >= 1:
        times = {1: "once", 2: "twice"}.get(f["n"], f"{_num(f['n'])} times")
        out += P("id", f" He's already been on the disabled list {times} this season.",
                 f" It comes after {_num(f['n']) if f['n'] > 1 else 'a'} trip{'s' if f['n'] > 1 else ''} to the "
                 f"disabled list earlier this season.")
    elif f.get("n", 0) >= 2:
        nth = {2: "second", 3: "third", 4: "fourth", 5: "fifth"}.get(f["n"], _ord(f["n"]))
        out += P("ih", f" It's his {nth} trip to the disabled list this season.",
                 f" It's the {nth} time this season he's gone on the disabled list.",
                 f" He's been on the disabled list {_num(f['n'] - 1)} other time{'s' if f['n'] > 2 else ''} this season.")
    if f.get("same") and f.get("injury"):
        when = _md(f["same"]) + (" last season" if f.get("last_year") else "")
        out += P("is", f" He went on the list with {f['injury']} back on {when}, too.",
                 f" It's the same injury that sent him to the list on {when}.",
                 f" He was out with {f['injury']} once before, on {when}.")
    return out


def il_link(P, f):
    """the sentence tying a move to a teammate's trip to the disabled list: f has up (a call-up: he went on it; else a
    send-down: he came off it), who ("2B Mark Grudzielanek"), gap (days from his going on it to the call-up), length
    (15/60), injury ("a pulled hamstring", or ""), pitcher (the one moved is a pitcher), same (a hitter for a hitter,
    an arm for an arm)"""
    w, n, inj = f["who"], f.get("length"), f.get("injury") or ""
    if f["up"]:
        g = f.get("gap", 0)
        when = " the same day" if g == 0 else " a day earlier" if g == 1 else f" {_num(g)} days earlier" if g > 1 else ""
        why = f" with {inj}" if inj else ""
        il = f"the {n}-day disabled list" if n else "the disabled list"
        opts = [f" He takes the roster spot of {w}, who went on {il}{when}{why}.",
                f" The call came with {w} headed to {il}{why}.",
                f" {w} went on {il}{when}{why}, opening the spot.",
                f" He fills the spot left by {w}, who went on {il}{when}{why}."]
        if f.get("same"):
            need = "an arm" if f.get("pitcher") else "a bat"
            opts += [(f" With {w} out with {inj}, the club needed {need}." if inj else
                      f" With {w} on {il}, the club needed {need}."),
                     f" He's there to fill in for {w}, who's on {il}{why}."]
        return P("il", *opts)
    opts = [f" The move makes room for {w}, back from the disabled list.",
            f" {w} came off the disabled list, and someone had to go.",
            f" It clears a roster spot for {w}, who's back from the disabled list.",
            f" With {w} back from the disabled list, the club needed the spot.",
            f" {w} is back from the disabled list, and the spot goes to him."]
    if inj:
        opts += [f" {w} is over {inj} and back on the roster.",
                 f" It makes room for {w}, back from {inj}."]
    return P("ia", *opts)


def prospect_up_story(P, f):
    """(head, body): f has club, full, who, last, frm (" from Omaha (AAA)" or ""), what ("top prospect"/"young
    star"), age (or None), years (his big-league seasons before this one)"""
    c, L, w, what = f["club"], f["last"], f["who"], f["what"]
    first = not f["years"] and not f.get("earlier")
    head = P("ph", f"{c} call up {what} {L}", f"{_cap(what)} {L} called up", f"{L}, the {_poss(c)} {what}, gets the call",
             f"{c} promote {what} {L}", f"{_cap(what)} {L} up with {c}", f"{c} bring up {what} {L}",
             f"{L} gets the call from the {c}", f"{c} turn to {what} {L}", f"{c} make room for {what} {L}",
             *((f"{L} headed to the majors for the first time", f"{c} bring up {what} {L} for his debut",
                f"{L} gets his first big-league call", f"Big-league debut ahead for {L}") if first else
               (f"{L} back in the majors", f"{c} recall {what} {L}")))
    body = P("pb", f"The {f['full']} called up {what} {w}{f['frm']}.",
             f"{w}, one of the {_poss(f['full'])} best young players, got the call{f['frm']}.",
             f"The wait is over for {w}: the {f['full']} brought him up{f['frm']}.",
             f"The {f['full']} promoted {what} {w}{f['frm']}.",
             f"{w} is up with the {f['full']}{f['frm']}, and he's the {what} the club has been waiting on.",
             f"The {f['full']} decided {w} was ready, calling him up{f['frm']}.",
             f"{w}, the {_poss(f['full'])} {what}, is in the big leagues{f['frm']}.")
    age = f["age"]
    if first:
        body += P("pa", f" He's {age}, and it's his first time in the majors." if age else
                  " It's his first time in the majors.",
                  f" It's the first big-league call of his career{f', at {age}' if age else ''}.",
                  f" At {age}, he's never played in the majors before." if age else
                  " He's never played in the majors before.",
                  f" The {age}-year-old will make his big-league debut." if age else
                  " He'll make his big-league debut.")
    elif not f["years"]:  # (up earlier this season, sent back down, and up again)
        body += P("pe", " He's back after a stint with the club earlier this season.",
                  " It's his second call this season.", " He was up earlier this season too" +
                  (f", and he's {age}." if age else "."))
    else:
        ys = f["years"]
        when = ", ".join(map(str, ys[:-1])) + (" and " if len(ys) > 1 else "") + str(ys[-1])
        taste = "a taste of the majors" if len(ys) == 1 else "time in the majors"
        body += P("pr", (f" He's {age}, and he's had {taste} before, in {when}." if age else
                         f" He's had {taste} before, in {when}."),
                  f" It isn't his first trip: he was in the majors in {when}.",
                  f" He's been here before, in {when}" + (f", and he's still only {age}." if age and age <= 24 else "."))
    return head, body


def veteran_down_story(P, f):
    """(head, body): f has club, full, who, last, farm, n (his big-league seasons), run (the first of an unbroken
    run of them up to last season, or None), age, now (how he's played this season, words after "He was"), how
    ("good"/"poor"/""), before (last season's, words after "after"), then (last season's, words after "he was",
    if he hasn't played this season), contract ((pay, years) or None), year"""
    c, L, w, n, farm = f["club"], f["last"], f["who"], f["n"], f["farm"]
    head = P("vh", f"Veteran {L} sent to the minors", f"{c} send down veteran {L}",
             f"{L}, {_an(n)} {n}-year big leaguer, sent down", f"{c} option {L} after {n} seasons in the majors",
             f"{L} back in the minors after {n} big-league seasons", f"{c} demote veteran {L}",
             f"Veteran {L} optioned by {c}", f"{L} sent down after {n} years in the majors",
             f"{c} send {L}, {_an(n)} {n}-year veteran, to the minors", f"Surprise move: {c} demote {L}"
             if f["how"] == "good" else f"{c} move veteran {L} off the roster")
    body = P("vb", f"The {f['full']} sent {w} down to {farm}.", f"{w} is headed to {farm}: the {f['full']} sent him down.",
             f"The {f['full']} optioned {w} to {farm}.", f"The {f['full']} demoted {w} to {farm}.",
             f"{w} is going to the minors: the {f['full']} sent him to {farm}.",
             f"The {f['full']} took {w} off the big-league roster and sent him to {farm}.",
             f"{w} was sent down to {farm} by the {f['full']}.")
    age, run = f["age"], f["run"]
    body += P("vn", f" He's played {n} seasons in the majors" + (f", every one since {run}" if run else "") +
              (f", and he's {age}." if age else "."),
              (f" The {age}-year-old has {n} big-league seasons behind him" if age else
               f" He has {n} big-league seasons behind him") + (f", all of them in a row since {run}." if run else "."),
              f" It's a rare trip to the minors for a player with {n} seasons in the majors" +
              (f" (every year since {run})" if run else "") + (f" at age {age}." if age else "."))
    now, before = f["now"], f["before"]
    if now:
        body += P("vf", f" He was {now} this season" + (f", after {before} last season." if before else "."),
                  f" This season he was {now}" + (f", after {before} a year ago." if before else "."),
                  f" He'd been {now} this season" + (f"; last season he was {f['then']}." if f.get("then") else "."))
        if f["how"] == "good":
            body += P("vg", " It's a surprise, given how he's played.",
                      " It's an odd move for a player putting up numbers like that.", " The numbers don't explain it.",
                      " Those aren't the numbers of a player headed down.", " On the numbers alone, he didn't earn it.",
                      " It's hard to see the move in his numbers.", " His numbers say he belongs in the majors.")
        elif f["how"] == "poor":
            body += P("vp", " The struggles caught up with him.", " The numbers made the move.",
                      " A rough season got him sent down.", " The club had seen enough.",
                      " He hadn't been getting it done.", " It's been a hard season for him.",
                      " The slump cost him his roster spot.")
    elif f.get("then"):
        body += P("vt", f" Last season he was {f['then']}.", f" A year ago he was {f['then']}.")
    con = f["contract"]
    if con:
        pay, yrs = con
        through = f["year"] + yrs - 1
        # (what's still to be paid: this season's share left, then the years after it)
        owed = round((pay * (yrs - 1) + pay * f.get("left", 1)) / 100_000) * 100_000
        if yrs > 1:
            body += P("vc", f" He's still owed {money(owed)}: {money(pay)} a year through {through}.",
                      f" The {c} still owe him about {money(owed)} through {through} ({money(pay)} a year).",
                      f" His contract has about {money(owed)} left on it, through {through}.",
                      f" The {c} are paying him {money(pay)} a year through {through}, about {money(owed)} still to come.",
                      f" That's about {money(owed)} still owed to a player in the minors, through {through}.",
                      f" He's signed through {through} at {money(pay)} a year.")
        else:
            body += P("vc", f" His {money(pay)} contract runs out after this season.",
                      f" He's in the last year of his deal, at {money(pay)}.",
                      f" His {money(pay)} deal is up after the season.",
                      f" It's the last year of his contract, worth {money(pay)}.")
    return head, body


def house_style(t):
    """the possessive of a name ending in s is s' (Jones', Royals'), and the Sox's is Sox'"""
    if not t or "'s" not in t:
        return t
    return re.sub(r"(?<=[A-Za-z]s)'s\b|(?<=[Ss]ox)'s\b", "'", t)


def _pick(seed, *opts):
    """one of opts, the same one every time for the same seed"""
    import zlib
    return opts[zlib.crc32(str(seed).encode()) % len(opts)]


def _an(n):
    """ "an" before a number said with a vowel sound (8, 11, 18, 80-89, 8.00, eight, eleven ...); "a" before the rest"""
    t = str(n).lstrip("+")
    if t[:1].isalpha():
        return "an" if t[0].lower() in "aeio" else "a"
    lead = t.split(".")[0].split("-")[0]
    return "an" if lead.startswith("8") or lead in ("11", "18") or (len(lead) in (5, 6) and lead[:2] in ("11", "18")) \
        else "a"


def _num(n):
    return NUMBERS[n] if 0 <= n < len(NUMBERS) else str(n)


def _ord(n):
    return ORDINAL.get(n) or f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _inning(n):
    """an inning as a word, AP style: "ninth", "10th" """
    return ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")[n - 1] \
        if 1 <= n <= 9 else _ord(n)


def _back(gb):
    """2.5 -> "2½ games back", 0.5 -> "half a game back" """
    if gb == 0.5:
        return "half a game back"
    whole = int(gb)
    return f"{whole}{'½' if gb != whole else ''} game{'s' if gb != 1 else ''} back"


def recaps(games, db, user=None, postseason=False, days=7):
    """The last `days` days of games, newest first: [(date number, [recap])]. A recap: the game, a headline, a few
    sentences (what happened, streaks made or ended, the series, the season series, the standings after it), and
    how notable it is (for the Game of the Day)."""
    played = sorted((g for g in games if g["played"]), key=lambda g: g["day"])
    if not played:
        return []
    allg = sorted(games, key=lambda g: g["day"])
    # series: the same two clubs, the same park, on days no more than two apart
    series_of = {}
    by_pair = collections.defaultdict(list)
    for g in allg:
        by_pair[(g["away"], g["home"])].append(g)
    for lst in by_pair.values():
        run = []
        for g in lst:
            if run and g["day"] - run[-1]["day"] > 2:
                for x in run:
                    series_of[id(x)] = run
                run = []
            run.append(g)
        for x in run:
            series_of[id(x)] = run
    keep = sorted({g["day"] for g in played})[-days:]
    first_kept = keep[0]
    rec = collections.defaultdict(lambda: [0, 0])
    form = collections.defaultdict(list)
    meet = collections.defaultdict(lambda: collections.Counter())
    hist = collections.defaultdict(list)  # (each club's games so far: (day, scored, allowed, innings))
    pair_n = collections.Counter(frozenset((g["away"], g["home"])) for g in games)
    pair_best = {}  # (the postseason: a Division Series starts with the postseason, a best of five)
    if postseason and games:
        first_day = min(g["day"] for g in games)
        starts = {}
        for g in games:
            p_ = frozenset((g["away"], g["home"]))
            starts[p_] = min(starts.get(p_, g["day"]), g["day"])
        pair_best = {p_: 5 if d_ <= first_day + 2 and pair_n[p_] <= 5 else 7 for p_, d_ in starts.items()}
    div_of = {t: int(db.teams[t].get(5, -1)) for t in db.franchises if t in db.teams}
    out = collections.OrderedDict((d, []) for d in reversed(keep))
    i = 0
    while i < len(played):
        d = played[i]["day"]
        today = [g for g in played if g["day"] == d]
        i += len(today)
        notes = []
        for g in today:
            a, h = g["away"], g["home"]
            win, lose = (a, h) if g["ar"] > g["hr"] else (h, a)
            before = {t: (form[t][-1] if form[t] else "", _streak_len(form[t])) for t in (win, lose)}
            rec[win][0] += 1
            rec[lose][1] += 1
            form[win].append("W")
            form[lose].append("L")
            meet[frozenset((a, h))][win] += 1
            prior = {t: list(hist[t]) for t in (win, lose)}
            wr_, lr_ = max(g["ar"], g["hr"]), min(g["ar"], g["hr"])
            hist[win].append((d, wr_, lr_, g["innings"]))
            hist[lose].append((d, lr_, wr_, g["innings"]))
            if d >= first_kept:
                notes.append((g, win, lose, before, dict(meet[frozenset((a, h))], _n=pair_n[frozenset((a, h))],
                                                          _best=pair_best.get(frozenset((a, h)), 7)), prior))
        if d < first_kept:
            continue
        snap = {t: tuple(rec[t]) for t in db.franchises}
        for g, win, lose, before, season, prior in notes:
            out[d].append(_recap(g, win, lose, before, season, series_of.get(id(g), [g]), snap, div_of, db, user,
                                 postseason, form, prior))
        out[d].sort(key=lambda r: -r["weight"])
        if out[d]:
            out[d][0]["gotd"] = True
    return list(out.items())


def _streak_len(f):
    k = 0
    while k < len(f) and f[-1 - k] == f[-1]:
        k += 1
    return k


def _comeback(g, win):
    """(the most the winner trailed by, the score then as (winner, loser), the inning) from the line score, or None:
    a game whose line doesn't add up to its score (an extra-inning one's stops at the 9th) isn't read."""
    al, hl = g.get("aline") or [], g.get("hline") or []
    if sum(al) != g["ar"] or sum(hl) != g["hr"] or not al:
        return None
    home_won = win == g["home"]
    a = h = 0
    worst = (0, (0, 0), 0)
    for i in range(len(al)):
        a += al[i]
        for _ in (0, 1):
            d = (h - a) if home_won else (a - h)
            if d < -worst[0]:
                worst = (-d, (h, a) if home_won else (a, h), i + 1)
            if i < len(hl) and _ == 0:
                h += hl[i]
    return worst if worst[0] else None


def _vary(g, *options):
    """One of the options, the same one for the same game every time (so a recap reads the same in every issue)"""
    return options[(g["day"] * 31 + (g["home"] % 997) * 7 + g["away"] % 991) % len(options)]


def team_note(g, win, lose, prior, c, cap, v):
    """One line on the game against each club's season before it (prior: {club: [(day, scored, allowed, innings)]}):
    a shutout (the first, the first in a while, the nth), a season high in runs, the record in one-run games or
    extra innings; for the loser, being shut out or the most runs allowed. The rarest first; or "" """
    wr, lr = max(g["ar"], g["hr"]), min(g["ar"], g["hr"])
    pw, pl = prior.get(win, []), prior.get(lose, [])
    if len(pw) < 8 or len(pl) < 8:
        return ""
    has = lambda t: "have" if c(t).startswith("the ") else "has"
    are = lambda t: "are" if c(t).startswith("the ") else "is"
    when = lambda d: f"{AP_MONTHS[day(d).month - 1]} {day(d).day}"
    if lr == 0:
        sh = [q for q in pw if q[2] == 0]
        if not sh:
            return v(f"It was the first shutout of the season for {c(win)}.",
                     f"{cap(c(win))} {has(win)} their first shutout of the year." if c(win).startswith("the ") else
                     f"It was {c(win)}{chr(39) if c(win).endswith('s') else chr(39) + 's'} first shutout of the year.",
                     f"That's the first time all season {c(win)} kept a team off the board.",
                     f"For the first time this season, {c(win)} didn't allow a run.",
                     f"{cap(c(win))} finally put up a zero for a whole game.",
                     f"A first this season for {c(win)}: nine innings without a run allowed.")
        if g["day"] - sh[-1][0] >= 25:
            return v(f"It was the first shutout for {c(win)} since {when(sh[-1][0])}.",
                     f"{cap(c(win))} hadn't thrown a shutout since {when(sh[-1][0])}.",
                     f"The last time {c(win)} kept a team scoreless was {when(sh[-1][0])}.",
                     f"{cap(c(win))} hadn't blanked anyone since {when(sh[-1][0])}.",
                     f"It had been a while: {c(win)}'s previous shutout came {when(sh[-1][0])}.".replace("s's", "s'"),
                     f"Zeros had been hard to come by for {c(win)}; the last shutout was {when(sh[-1][0])}.",
                     f"{cap(c(win))} had their last one {when(sh[-1][0])}.")
        if len(sh) + 1 >= 4:
            n_ = len(sh) + 1
            return v(f"That's shutout No. {n_} for {c(win)} this season.",
                     f"{cap(c(win))} {has(win)} {_num(n_)} shutouts this season.",
                     f"It's the {ORD_WORDS[min(n_, len(ORD_WORDS) - 1)]} shutout of the season for {c(win)}.",
                     f"{cap(c(win))} keep piling up zeros: {_num(n_)} shutouts so far." if c(win).startswith("the ") else
                     f"{cap(c(win))} keeps piling up zeros: {_num(n_)} shutouts so far.",
                     f"No. {n_} in the shutout column for {c(win)}.",
                     f"{cap(c(win))} {has(win)} now blanked opponents {_num(n_)} times.")
    big = [q[1] - q[2] for q in pw if q[1] > q[2]]
    if wr - lr >= 8 and big and wr - lr > max(big):
        return v(f"It was the most lopsided win of the season for {c(win)}.",
                 f"{cap(c(win))} hadn't won by that much all year.",
                 f"No win this season had come by more for {c(win)}.",
                     f"It was {c(win)}'s biggest win of the year.".replace("s's", "s'"),
                     f"{cap(c(win))} hadn't won by more this season.",
                     f"That's the widest margin of any win this season for {c(win)}.", f"It's the biggest win yet for {c(win)}.")
    worst = [q[2] - q[1] for q in pl if q[2] > q[1]]
    if wr - lr >= 8 and worst and wr - lr > max(worst):
        return v(f"It was the worst loss of the season for {c(lose)}.",
                 f"{cap(c(lose))} hadn't lost by that much all year.",
                     f"No loss this season had been this lopsided for {c(lose)}.",
                     f"It was {c(lose)}'s most one-sided defeat of the year.".replace("s's", "s'"),
                     f"{cap(c(lose))} hadn't lost by more this season.",
                     f"A day to forget: the worst loss of the season for {c(lose)}.", f"It was a rough one for {c(lose)}, the most lopsided loss of the year.")
    if wr >= 9 and wr > max(q[1] for q in pw):
        return v(f"It was a season high in runs for {c(win)}.", f"{cap(c(win))} hadn't scored that many all season.",
                 f"No game this season had produced more runs for {c(win)}.",
                     f"{cap(c(win))}' bats had their best game of the year.".replace("s'' ", "s' ") if c(win).endswith(("s", "Sox")) else
                     f"{cap(c(win))}'s bats had their best game of the year.",
                     f"The offense put up a season high for {c(win)}.",
                     f"{cap(c(win))} hadn't scored more in a game this season.")
    if lr == 0:
        shut = sum(1 for q in pl if q[1] == 0) + 1
        if shut == 1:
            return v(f"It was the first time all season {c(lose)} had been shut out.",
                     f"{cap(c(lose))} had scored in every game until now.",
                     f"It was the first shutout loss of the season for {c(lose)}.",
                     f"{cap(c(lose))} hadn't been held scoreless this season.",
                     f"For the first time all year, {c(lose)} didn't score.",
                     f"A first for {c(lose)}: a game without a run.")
        if shut >= 4:
            return v(f"{cap(c(lose))} {have_(lose, has)} been shut out {_num(shut)} times now.",
                     f"That's the {ORD_WORDS[min(shut, len(ORD_WORDS) - 1)]} time {c(lose)} {have_(lose, has)} been "
                     "blanked.",
                     f"{cap(c(lose))} {have_(lose, has)} now gone scoreless in {_num(shut)} games.",
                     f"Shutout loss No. {shut} for {c(lose)}.",
                     f"It's {_num(shut)} shutout losses now for {c(lose)}.",
                     f"Runs keep being a problem for {c(lose)}: that's {_num(shut)} shutouts against.")
    if wr >= 10 and wr > max(q[2] for q in pl):
        return v(f"It was the most runs {c(lose)} {have_(lose, has)} allowed all season.",
                 f"No one had scored that many against {c(lose)} this season.",
                     f"{cap(c(lose))} hadn't given up that many runs all year.",
                     f"It was a season high in runs allowed for {c(lose)}.",
                     f"The pitching had its worst game of the season for {c(lose)}.",
                     f"No opponent had scored that many on {c(lose)} this season.")
    if wr - lr == 1:
        one = [q for q in pw if abs(q[1] - q[2]) == 1]
        w1 = sum(1 for q in one if q[1] > q[2]) + 1
        l1 = len(one) + 1 - w1
        if w1 + l1 >= 8 and (w1 >= 2 * l1 or l1 >= 2 * w1):
            if w1 > l1:
                return v(f"{cap(c(win))} {are(win)} {w1}-{l1} in one-run games.",
                         f"That's {w1}-{l1} in one-run games for {c(win)}.",
                         f"{cap(c(win))} {'keep' if c(win).startswith('the ') else 'keeps'} winning the close ones: "
                         f"{w1}-{l1} in one-run games.",
                         f"Another close one for {c(win)}, now {w1}-{l1} in games decided by a run.",
                     f"{cap(c(win))} {are(win)} winning the tight ones: {w1}-{l1} by a run.",
                     f"Close games go {c(win)}'s way: {w1}-{l1} in one-run games.".replace("s's way", "s' way"),
                     f"One-run games have been good to {c(win)} ({w1}-{l1}).")
            return v(f"It was {'only ' if w1 > 1 else ''}the {ORD_WORDS[min(w1, len(ORD_WORDS) - 1)]} one-run win in "
                     f"{_num(w1 + l1)} tries for {c(win)}.",
                     f"A rare close win for {c(win)}, now {w1}-{l1} in one-run games.",
                     f"{cap(c(win))} {are(win)} still just {w1}-{l1} in one-run games.",
                     f"Close games haven't been kind to {c(win)}: {w1}-{l1} in them.",
                     f"{cap(c(win))} finally won a close one; {'they are' if c(win).startswith('the ') else 'that makes it'} {w1}-{l1} by a run.",
                     f"Even after this one, {c(win)} {are(win)} {w1}-{l1} in one-run games.")
    if g["innings"] > 9:
        ex = [q for q in pw if q[3] > 9]
        we = sum(1 for q in ex if q[1] > q[2]) + 1
        le = len(ex) + 1 - we
        if we + le >= 4:
            if we > le:
                return v(f"{cap(c(win))} {are(win)} {we}-{le} in extra innings.",
                         f"That's {we}-{le} in extra innings for {c(win)}.",
                         f"{cap(c(win))} {'improve' if c(win).startswith('the ') else 'improves'} to {we}-{le} in "
                         "extras.",
                         f"Extra innings belong to {c(win)} this season: {we}-{le}.",
                         f"{cap(c(win))} keep winning the long ones: {we}-{le} in extras." if c(win).startswith("the ") else
                         f"{cap(c(win))} keeps winning the long ones: {we}-{le} in extras.",
                         f"Another extra-inning win for {c(win)}, now {we}-{le}.")
            return v(f"It was {'only ' if we > 1 else ''}the {ORD_WORDS[min(we, len(ORD_WORDS) - 1)]} extra-inning "
                     f"win in {_num(we + le)} tries for {c(win)}.",
                     f"{cap(c(win))} {are(win)} now {we}-{le} in extra innings.",
                     f"Extra innings haven't been kind to {c(win)}, even after this one: {we}-{le}.",
                     f"A rare extra-inning win for {c(win)}, now {we}-{le} in them.",
                     f"{cap(c(win))} finally won one in extras; {'they are' if c(win).startswith('the ') else 'that makes it'} {we}-{le}.",
                     f"Still {we}-{le} in extra innings for {c(win)}.")
    return ""


def have_(t, has):
    return has(t)


def _recap(g, win, lose, before, season, series, snap, div_of, db, user, postseason, form, prior=None):
    wr, lr = max(g["ar"], g["hr"]), min(g["ar"], g["hr"])
    wh, lh = (g["ah"], g["hh"]) if win == g["away"] else (g["hh"], g["ah"])
    home_won = win == g["home"]
    inn = g["innings"]
    margin = wr - lr
    # a walk-off: the home team won in extras, or in the 9th from behind or tied after the top of it
    walkoff = home_won and (inn > 9 or len(g.get("hline") or []) >= 9 and sum(g["hline"]) == g["hr"] and
                            sum(g["hline"][:8]) <= g["ar"])  # (no line score: no telling, so no walk-off)
    C = db.club
    shared = collections.Counter(db.city(t) for t in db.franchises)

    def c(t):  # the city, or "the White Sox" where two clubs share it (Chicago, New York)
        return db.city(t) if shared[db.city(t)] == 1 else f"the {C(t)}"

    def cap(x):
        return x[0].upper() + x[1:]

    def poss(t):
        x = c(t)
        return x + ("'" if x.endswith(("s", "Sox")) else "'s")
    W, L = C(win), C(lose)
    # the headline (the wording varied by game: _vary)
    v = lambda *o: _vary(g, *o)
    cb = _comeback(g, win)
    down = cb[0] if cb else 0
    unread = cb is None and inn > 9  # (an extra-inning line stops at the 9th: who led when isn't known)
    if lh == 0:
        head, weight = f"No-hitter! {W} hold {db.city(lose) if shared[db.city(lose)] == 1 else C(lose)} hitless", 6.0
    elif walkoff and down >= 3:
        head, weight = v(f"{W} rally from {down} down, walk off in the {_inning(inn)}",
                         f"{W} erase {_num(down)}-run hole, win it in the {_inning(inn)}", f"{W} come all the way back, walk off on {c(lose)}",
                         f"From {down} down, {W} walk off in the {_inning(inn)}", f"{W} stun {c(lose)} with a walk-off comeback",
                         f"Down {down}, {W} rally to walk off {c(lose)}"), 3.0
    elif walkoff:
        trailed = wr - g["hline"][-1] < lr  # (the home side behind going into its last at-bat)
        head, weight = v(f"{W} walk off in the {_inning(inn)}", f"{W} win it in the {_inning(inn)}",
                         f"Walk-off win for {W}", f"{W} walk off on {c(lose)}",
                         f"{W} walk off on {c(lose)}, {wr}-{lr}", f"{W} beat {c(lose)} in their last at-bat",
                         f"{W} win it late against {c(lose)}, {wr}-{lr}", f"{W} end it in the {_inning(inn)} against "
                         f"{c(lose)}",
                         # (a comeback in the last at-bat: behind going into it)
                         f"Last licks: {W} {wr}, {db.city(lose) if shared[db.city(lose)] == 1 else C(lose)} {lr}"
                         if trailed else f"{W} walk off with {'an' if str(wr).startswith('8') or wr in (11, 18) else 'a'} "
                                         f"{wr}-{lr} win",
                         f"{W} rally late, walk off {wr}-{lr}" if trailed else f"{W} walk off {c(lose)}, {wr}-{lr}"), 2.4
    elif down >= 4:
        head, weight = v(f"{W} rally from {down} down to beat {c(lose)}", f"{W} storm back to top {c(lose)}",
                         f"{W} erase {_num(down)}-run deficit", f"{W} come back on {c(lose)}", f"{W} rally past {c(lose)}, {wr}-{lr}",
                         f"{W} dig out of {_an(_num(down))} {_num(down)}-run hole", f"{W} overcome early deficit to beat {c(lose)}"), 2.0 + 0.15 * (down - 4)
    elif inn > 9:
        head, weight = v(f"{W} outlast {c(lose)} in {inn}", f"{W} win in {inn} innings",
                         f"{W} prevail in {inn}", f"{W} survive {c(lose)} in {inn} innings", f"{W} last longer, beat {c(lose)} in {inn}",
                         f"{W} take marathon from {c(lose)}"), 2.0
    elif lh == 1:
        head, weight = v(f"{W} one-hit {c(lose)}", f"{W} hold {c(lose)} to one hit", f"{W} one-hit {c(lose)}, {wr}-{lr}", f"Just one hit for {c(lose)} as {W} win",
                         f"{W} pitchers allow one hit", f"{c(lose)[0].upper() + c(lose)[1:]} held to a single hit by {W}",
                         f"{W} nearly no-hit {c(lose)}"), 2.6
    elif lr == 0 and margin >= 8:  # (a shutout and a rout)
        head, weight = v(f"{W} rout {c(lose)}, {wr}-0", f"{W} pound {c(lose)} in {wr}-0 shutout",
                         f"{W} blank {c(lose)} in {_an(wr)} {wr}-0 rout", f"{W} bury {c(lose)}, {wr}-0", f"{W} crush {c(lose)} without allowing a run",
                         f"{W} romp past {c(lose)}, {wr}-0"), 1.5
    elif lr == 0:
        head, weight = v(f"{W} blank {c(lose)}, {wr}-0", f"{W} shut out {c(lose)}", f"{W} shut down {c(lose)}, {wr}-0",
                         f"Shutout for {W}", f"{W} keep {c(lose)} off the board", f"{W} hold {c(lose)} scoreless",
                         f"{W} pitch a shutout against {c(lose)}"), 1.4
    elif margin >= 10:
        head, weight = v(f"{W} pound {c(lose)}, {wr}-{lr}", f"{W} rout {c(lose)}", f"{W} hammer {c(lose)}, {wr}-{lr}",
                         f"{W} bury {c(lose)}", f"{W} run away from {c(lose)}, {wr}-{lr}",
                         f"{W} blow out {c(lose)}"), 1.3
    elif wr + lr >= 18:
        head, weight = v(f"{W} win {wr}-{lr} slugfest", f"{W} outslug {c(lose)}, {wr}-{lr}",
                         f"{W} survive {wr}-{lr} shootout", f"Runs galore as {W} top {c(lose)}", f"{W} win the slugfest, {wr}-{lr}",
                         f"{W} outscore {c(lose)} in {wr}-{lr} free-for-all"), 1.4
    elif margin == 1:
        head, weight = v(f"{W} edge {c(lose)}, {wr}-{lr}", f"{W} nip {c(lose)}, {wr}-{lr}",
                         f"{W} slip past {c(lose)}", f"{W} hold off {c(lose)}, {wr}-{lr}" if not (down or walkoff or unread) else
                         f"{W} get by {c(lose)}, {wr}-{lr}", f"{W} squeeze past {c(lose)}",
                         f"{W} win a close one over {c(lose)}"), 1.3
    elif margin >= 5:
        head, weight = v(f"{W} roll past {c(lose)}", f"{W} cruise past {c(lose)}, {wr}-{lr}",
                         f"{W} breeze by {c(lose)}", f"{W} handle {c(lose)}, {wr}-{lr}", f"{W} pull away from {c(lose)}",
                         f"{W} coast past {c(lose)}, {wr}-{lr}"), 1.0
    else:
        head, weight = v(f"{W} top {c(lose)}, {wr}-{lr}", f"{W} beat {c(lose)}, {wr}-{lr}",
                         f"{W} get past {c(lose)}", f"{W} down {c(lose)}, {wr}-{lr}",
                         f"{W} take one from {c(lose)}", f"{W} get the win over {c(lose)}",
                         f"{W} take care of {c(lose)}, {wr}-{lr}"), 1.0
    where = f"at {db.city(g['home'])}" if not home_won else "at home"
    when = day(g["day"]).strftime("%A")
    verb = (v("beat", "defeated", "topped", "got past", "took down", "took care of") if margin < 5 else
            v("beat", "handled", "cruised past", "pulled away from", "rolled past", "eased past") if margin < 8 else
            v("routed", "rolled over", "pounded", "crushed", "blew out", "hammered"))
    if margin == 1:
        verb = v("beat", "edged", "slipped past", "squeezed past", "nipped", "got by") if unread else \
            v("beat", "edged", "held off", "slipped past", "squeezed past", "nipped")
    if walkoff or down:  # (the winners came from even or behind: nothing to "hold off")
        verb = (v("beat", "edged", "rallied past", "came back to beat", "nipped", "rallied to beat") if margin == 1 else
                v("beat", "topped", "rallied past", "came back to beat", "stormed back to beat", "rallied to beat")) if down \
            else v("beat", "edged", "slipped past", "nipped", "squeezed past", "got by") if margin == 1 else \
            v("beat", "topped", "got past", "took down", "defeated", "took care of")
    tail = (f" in {inn} innings" if inn > 9 and not walkoff else "") + \
        (f", winning it in the bottom of the {_inning(inn)}" if walkoff else "") + "."
    gk = dict(g, day=g["day"] + 3)  # (the lede's shape picked apart from the headline's words)
    text = [_vary(gk, f"The {db.full(win)} {verb} the {db.full(lose)} {wr}-{lr} {where} on {when}" + tail,
                  f"On {when}, the {db.full(win)} {verb} the {db.full(lose)} {wr}-{lr} {where}" + tail,
                  f"The {db.full(win)} {verb} the {db.full(lose)} on {when}, {wr}-{lr}, {where}" + tail,
                  f"The {db.full(win)} {verb} the {db.full(lose)} {wr}-{lr} {where} on {when}" + tail,
                  f"{when} went to the {db.full(win)}, who {verb} the {db.full(lose)} {wr}-{lr} {where}" + tail,
                  f"{where[0].upper() + where[1:]} on {when}, the {db.full(win)} {verb} the {db.full(lose)} {wr}-{lr}" + tail)]
    if down >= 3:
        wsc, lsc = cb[1]
        text.append(v(f"{cap(c(win))} trailed {lsc}-{wsc} in the {_inning(cb[2])} before coming back.",
                      f"{cap(c(win))} {'were' if c(win).startswith('the ') else 'was'} down {lsc}-{wsc} in the "
                      f"{_inning(cb[2])} and rallied.",
                      f"It was {lsc}-{wsc} {c(lose)} in the {_inning(cb[2])} before {c(win)} came back.",
                      f"{cap(c(win))} fell behind {lsc}-{wsc} in the {_inning(cb[2])} but came back.",
                      f"{cap(c(lose))} led {lsc}-{wsc} in the {_inning(cb[2])}; it didn't hold.",
                      f"The comeback started from {lsc}-{wsc} down in the {_inning(cb[2])}."))
        weight += 0.1
    hs = "s" if lh != 1 else ""
    if lh == 0:
        text.append(v(f"{cap(c(lose))} didn't get a hit.", f"{cap(c(lose))} went hitless.",
                      f"Not one {C(lose)} hitter got a hit.", f"{cap(c(lose))} never got a hit.",
                      f"Every {C(lose)} at-bat came up empty.", f"Nine innings, no hits for {c(lose)}."))
    elif wh < lh:
        text.append(v(f"{cap(c(win))} won it despite being outhit {lh}-{wh}.",
                      f"{cap(c(lose))} outhit {c(win)} {lh}-{wh} and still lost.",
                      f"It wasn't the prettiest win: {c(lose)} had more hits, {lh} to {wh}.",
                      f"{cap(c(win))} made the most of {wh} hits; {c(lose)} had {lh}.",
                      f"Hits favored {c(lose)}, {lh}-{wh}; the score didn't.",
                      f"{cap(c(win))} got more out of fewer hits ({wh} to {lh})."))
    elif lr == 0 and lh <= 4:
        text.append(v(f"{cap(c(lose))} managed only {_num(lh)} hit{hs}.", f"{cap(c(lose))} had just {_num(lh)} hit{hs}.",
                      f"{cap(c(lose))} scratched out only {_num(lh)} hit{hs}.",
                      f"Only {_num(lh)} hit{hs} for {c(lose)}.", f"{cap(c(lose))} could do little: {_num(lh)} hit{hs}.",
                      f"{cap(c(lose))} were held to {_num(lh)} hit{hs}." if c(lose).startswith("the ") else
                      f"{cap(c(lose))} was held to {_num(lh)} hit{hs}."))
    elif wh >= 15:
        text.append(v(f"{cap(c(win))} piled up {wh} hits.", f"{cap(c(win))} pounded out {wh} hits.",
                      f"The {C(win)} banged out {wh} hits.", f"{cap(c(win))} had {wh} hits on the day.", f"The {C(win)} offense rolled up {wh} hits.",
                      f"It was {_an(wh)} {wh}-hit day for {c(win)}."))
    le = g["ae"] if lose == g["away"] else g["he"]
    if le >= 3:
        text.append(v(f"{cap(c(lose))} made {_num(le)} errors.", f"{cap(c(lose))} hurt {'themselves' if c(lose).startswith('the ') else 'itself'} with {_num(le)} errors.",
                      f"Sloppy defense hurt {c(lose)}: {_num(le)} errors.",
                      f"{cap(c(lose))} kicked it around, committing {_num(le)} errors.",
                      f"{_num(le).capitalize()} errors didn't help {c(lose)}.",
                      f"The gloves let {c(lose)} down: {_num(le)} errors."))
    # streaks: made or ended
    ws = _streak_len(form[win]) if form[win] and form[win][-1] == "W" else 0
    lb, ln = before[lose]
    wb, wn = before[win]
    if lb == "W" and ln >= 3:
        text.append(v(f"The loss snapped {poss(lose)} {_num(ln)}-game winning streak.",
                      f"{cap(poss(lose))} {_num(ln)}-game winning streak is over.",
                      f"It ended {_an(_num(ln))} {_num(ln)}-game winning streak for {c(lose)}.",
                      f"{cap(c(lose))} had won {_num(ln)} straight before this one.",
                      f"So much for {poss(lose)} {_num(ln)}-game run.",
                      f"{cap(c(win))} put an end to {poss(lose)} {_num(ln)}-game streak."))
        weight += 0.3
    elif wb == "L" and wn >= 4:
        text.append(v(f"The win ended {_an(_num(wn))} {_num(wn)}-game skid for {c(win)}.",
                      f"{cap(c(win))} finally stopped {_an(_num(wn))} {_num(wn)}-game losing streak.",
                      f"It snapped {_an(_num(wn))} {_num(wn)}-game slide for {c(win)}.",
                      f"{cap(c(win))} had lost {_num(wn)} in a row before this one.",
                      f"The {_num(wn)}-game losing streak is over for {c(win)}.",
                      f"A much-needed win: {c(win)} had dropped {_num(wn)} straight."))
        weight += 0.3
    elif ws >= 3:
        hv = "have" if c(win).startswith("the ") else "has"
        text.append(v(f"{cap(c(win))} {hv} won {_num(ws)} straight.",
                      f"That's {_num(ws)} wins in a row for {c(win)}.",
                      f"{cap(c(win))} {hv} now won {_num(ws)} in a row.",
                      f"The streak is up to {_num(ws)} for {c(win)}.",
                      f"{cap(c(win))} {'keep' if hv == 'have' else 'keeps'} rolling: {_num(ws)} straight wins.",
                      f"Make it {_num(ws)} in a row for {c(win)}."))
        weight += 0.1 * ws
    tn = "" if postseason else team_note(g, win, lose, prior or {}, c, cap, v)  # (the game against each club's season so far)
    if tn:
        text.append(tn)
        weight += 0.1
    # the series
    played_s = [x for x in series if x["played"] and x["day"] <= g["day"]]
    n_all, k = len(series), len(played_s)
    wins = collections.Counter((x["away"] if x["ar"] > x["hr"] else x["home"]) for x in played_s)
    a_w, b_w = wins[win], wins[lose]
    size = f"{_num(n_all)}-game" if n_all > 1 else ""
    if postseason:  # the playoff series, from every meeting of the two (the schedule then holds only the playoffs)
        sw, sl = season.get(win, 0), season.get(lose, 0)
        need = 3 if season.get("_best", 7) == 5 else 4  # (a Division Series: best of five)
        lg_ = lambda t: int(db.teams.get(t, {}).get(4, -1))
        al = ("AL", "NL")[lg_(win)] if lg_(win) in (0, 1) else ""
        ws = lg_(win) != lg_(lose)
        rnd = "the World Series" if ws else f"the {al}{'DS' if need == 3 else 'CS'}" if al else "the series"
        nxt = "the World Series" if need == 4 else f"the {al}CS" if al else "the next round"
        pl = c(win).startswith("the ")
        if sw >= need:
            if ws:
                text.append(v(f"{cap(c(win))} {'win' if pl else 'wins'} the World Series, {sw} games to {sl}.",
                              f"{cap(c(win))} {'are' if pl else 'is'} the World Series champion, {sw}-{sl}.",
                              f"That's the World Series: {c(win)} {'take' if pl else 'takes'} it {sw}-{sl}.",
                              f"{cap(c(win))} {'are' if pl else 'is'} baseball's {'champions' if pl else 'champion'}, {sw} games to {sl}.",
                              f"The title belongs to {c(win)}, {sw}-{sl} winners of the World Series.",
                              f"{cap(c(win))} {'finish' if pl else 'finishes'} off the World Series, {sw}-{sl}."))
            else:
                text.append(v(f"{cap(c(win))} {'win' if pl else 'wins'} {rnd} {sw}-{sl} and {'move' if pl else 'moves'} "
                              f"on to {nxt}.",
                              f"{cap(c(win))} {'take' if pl else 'takes'} {rnd}, {sw} games to {sl}; next is {nxt}.",
                              f"On to {nxt} for {c(win)}, {sw}-{sl} winners of {rnd}.",
                              f"{cap(c(win))} {'close' if pl else 'closes'} out {rnd}, {sw}-{sl}, and {'head' if pl else 'heads'} to {nxt}.",
                              f"{rnd[0].upper() + rnd[1:]} goes to {c(win)}, {sw}-{sl}; {nxt} is next.",
                              f"{cap(c(win))} {'advance' if pl else 'advances'} to {nxt} after taking {rnd} {sw}-{sl}."))
            weight += 0.6
        elif sw == sl:
            text.append(v(f"{rnd[0].upper() + rnd[1:]} is tied {sw}-{sl}.", f"It's {sw}-{sl} in {rnd}.",
                          f"All even in {rnd}, {sw}-{sl}.", f"{rnd[0].upper() + rnd[1:]} is even again at {sw}-{sl}.",
                          f"Neither side has the edge in {rnd}: {sw}-{sl}.", f"It's a {sw}-{sl} series now."))
        else:
            lead = win if sw > sl else lose
            pl_ = c(lead).startswith("the ")
            one = max(sw, sl) == need - 1
            text.append(v(f"{cap(c(lead))} {'lead' if pl_ else 'leads'} {rnd} {max(sw, sl)}-{min(sw, sl)}.",
                          f"It's {max(sw, sl)}-{min(sw, sl)} {c(lead)} in {rnd}." if not pl_ else
                          f"The {C(lead)} are up {max(sw, sl)}-{min(sw, sl)} in {rnd}.",
                          (f"{cap(c(lead))} {'are' if pl_ else 'is'} one win from "
                           f"{'the title' if ws else nxt}, up {max(sw, sl)}-{min(sw, sl)}.") if one else
                          f"{cap(c(lead))} {'lead' if pl_ else 'leads'} {rnd} {max(sw, sl)}-{min(sw, sl)}.",
                          f"{cap(c(lead))} {'have' if pl_ else 'has'} the edge in {rnd}, {max(sw, sl)}-{min(sw, sl)}.",
                          f"{rnd[0].upper() + rnd[1:]} stands at {max(sw, sl)}-{min(sw, sl)}, {c(lead)}.",
                          f"{cap(c(lead))} {'are' if pl_ else 'is'} {max(sw, sl)}-{min(sw, sl)} up in {rnd}."))
    elif n_all > 1:
        if k == n_all:
            if b_w == 0:
                text.append(v(f"{cap(c(win))} swept the {size} series.", f"It completed a {size} sweep for {c(win)}.",
                              f"{cap(c(win))} finished off the sweep.", f"A {size} sweep for {c(win)}.".replace("A 8", "An 8").replace("A eight", "An eight"),
                              f"{cap(c(win))} took all {_num(n_all)} games of the series.",
                              f"{cap(c(lose))} leave{'' if c(lose).startswith('the ') else 's'} without a win in the series.",
                              f"Clean sweep: {c(win)} won every game of the {size} series."))
                weight += 0.3
            elif a_w == b_w:
                text.append(v(f"The teams split the {size} series.", f"The {size} series ended in a split.",
                              "They split the series.", f"Neither side won the {size} series.", f"The {size} series was a draw.", "Each side won one."
                              if n_all == 2 else f"The {size} series finished even."))
            else:
                lead = win if a_w > b_w else lose
                text.append(v(f"{cap(c(lead))} took the {size} series, {max(a_w, b_w)}-{min(a_w, b_w)}.",
                              f"{cap(c(lead))} won the {size} series, {max(a_w, b_w)}-{min(a_w, b_w)}.",
                              f"The {size} series went to {c(lead)}, {max(a_w, b_w)}-{min(a_w, b_w)}.",
                              f"That gave {c(lead)} the series, {max(a_w, b_w)} games to {min(a_w, b_w)}.",
                              f"{cap(c(lead))} {'come' if c(lead).startswith('the ') else 'comes'} away with the series, {max(a_w, b_w)}-{min(a_w, b_w)}.",
                              f"Series to {c(lead)}, {max(a_w, b_w)}-{min(a_w, b_w)}."))
        elif k == 1:
            text.append(v(f"It was the opener of a {size} series.", f"It opened a {size} series.",
                          f"That was Game 1 of a {size} series.", f"The {size} series is underway.",
                          f"It was the first of {_num(n_all)} between them.", f"Game 1 of {_num(n_all)} went to {c(win)}."))
        elif a_w == b_w:
            text.append(v(f"The series is tied {a_w}-{b_w}.", f"It's {a_w}-{b_w} in the series.",
                          f"The series is even at {a_w}-{b_w}.", f"The series is all even, {a_w}-{b_w}.",
                          f"Each side has {_num(a_w)} win{'s' if a_w != 1 else ''} in the series.",
                          f"The series is knotted, {a_w}-{b_w}."))
        else:
            lead = win if a_w > b_w else lose
            lv = 'lead' if c(lead).startswith('the ') else 'leads'
            hv = 'have' if c(lead).startswith('the ') else 'has'
            text.append(v(f"{cap(c(lead))} {lv} the series {max(a_w, b_w)}-{min(a_w, b_w)}.",
                          f"It's {max(a_w, b_w)}-{min(a_w, b_w)} {c(lead)} in the series." if min(a_w, b_w) else
                          f"{cap(c(lead))} {hv} won both games so far." if a_w + b_w == 2 else
                          f"{cap(c(lead))} {hv} won all {_num(a_w + b_w)} games so far.",
                          f"{cap(c(lead))} {hv} the edge in the series, {max(a_w, b_w)}-{min(a_w, b_w)}.",
                          f"{cap(c(lead))} {'are' if c(lead).startswith('the ') else 'is'} up {max(a_w, b_w)}-{min(a_w, b_w)} in the series.",
                          f"The series stands at {max(a_w, b_w)}-{min(a_w, b_w)}, {c(lead)}.", f"{cap(c(lead))} {'are' if c(lead).startswith('the ') else 'is'} ahead in the series, {max(a_w, b_w)}-{min(a_w, b_w)}."))
    sw, sl = season.get(win, 0), season.get(lose, 0)
    if not postseason and sw + sl >= 3 and sw + sl > k:
        if sw == sl:
            text.append(v(f"The season series is tied {sw}-{sl}.", f"They're {sw}-{sl} against each other this season.",
                          f"The season series is even at {sw}-{sl}.", f"Neither club has the edge this year: {sw}-{sl}.",
                          f"It's {sw}-{sl} between them this season.", f"The season series stands at {sw} apiece."))
        elif sl == 0:
            hv_ = 'have' if c(win).startswith('the ') else 'has'
            text.append(v(f"{cap(c(win))} {hv_} won all {_num(sw)} meetings this season.",
                          f"{cap(c(win))} {'are' if hv_ == 'have' else 'is'} {sw}-0 against {c(lose)} this season.",
                          f"{cap(c(lose))} {'have' if c(lose).startswith('the ') else 'has'} yet to beat {c(win)} this year.",
                          f"It's {sw}-0 {c(win)} in the season series.",
                          f"{cap(c(win))} {hv_} owned this matchup: {_num(sw)} wins in {_num(sw)} games.",
                          f"Still no wins for {c(lose)} against {c(win)} this season ({sl}-{sw})."))
        else:
            lead = win if sw > sl else lose
            lv_ = 'lead' if c(lead).startswith('the ') else 'leads'
            text.append(v(f"{cap(c(lead))} {lv_} the season series {max(sw, sl)}-{min(sw, sl)}.",
                          f"{cap(c(lead))} {'are' if lv_ == 'lead' else 'is'} {max(sw, sl)}-{min(sw, sl)} against them this season.",
                          f"The season series: {c(lead)}, {max(sw, sl)}-{min(sw, sl)}.",
                          f"{cap(c(lead))} {'have' if lv_ == 'lead' else 'has'} the upper hand this year, {max(sw, sl)}-{min(sw, sl)}.",
                          f"This season it's {max(sw, sl)}-{min(sw, sl)} {c(lead)}.",
                          f"{cap(c(lead))} {'have' if lv_ == 'lead' else 'has'} won {_num(max(sw, sl))} of the {_num(sw + sl)} meetings."))
    # the standings after the day's games (not in the season's first days: an 0-1 club "tied for first" says nothing)
    if not postseason and min(sum(snap.get(win, (0, 0))), sum(snap.get(lose, (0, 0)))) >= 5:
        bits = []
        for t in (win, lose):
            dv = div_of.get(t)
            mates = [m for m in db.franchises if div_of.get(m) == dv]
            if not mates:
                continue
            pct = lambda m: snap[m][0] / max(1, sum(snap[m]))
            top = max(mates, key=lambda m: (pct(m), snap[m][0]))
            gb = ((snap[top][0] - snap[t][0]) + (snap[t][1] - snap[top][1])) / 2
            tied = gb == 0 and sum(1 for m in mates if ((snap[top][0] - snap[m][0]) + (snap[m][1] - snap[top][1])) == 0) > 1
            spot = ("tied for first" if tied else "in first") if gb == 0 else _back(gb)
            bits.append((t, f"{snap[t][0]}-{snap[t][1]}", spot, DIVISIONS[dv]) if 0 <= dv < 6 else None)
            if gb <= 2:
                weight += 0.25
        bits = [b for b in bits if b]
        if len(bits) == 2:
            (t1, r1, s1, d1), (t2, r2, s2, d2) = bits
            short = lambda sp: "first" if sp == "in first" else sp
            opts = [f"The {C(t1)} ({r1}) are {s1} in the {d1}; the {C(t2)} ({r2}) are {s2} in the {d2}.",
                    f"The {C(t1)} improved to {r1}, {short(s1)} in the {d1}; the {C(t2)} fell to {r2}, "
                    f"{short(s2)} in the {d2}.",
                    f"At {r1}, the {C(t1)} are {s1} in the {d1}. The {C(t2)} ({r2}) are {s2} in the {d2}.",
                    f"In the standings: the {C(t1)} ({r1}) are {s1} in the {d1}, the {C(t2)} ({r2}) {s2} in the "
                    f"{d2}.",
                    f"The {C(t1)} are {r1}, {s1} in the {d1}. The {C(t2)}, at {r2}, are {s2} in the {d2}.",
                    f"Where they stand: the {C(t1)} ({r1}) {s1} in the {d1}, the {C(t2)} ({r2}) {s2} in the {d2}.",
                    f"The {C(t1)} moved to {r1} ({short(s1)}, {d1}); the {C(t2)} dropped to {r2} ({short(s2)}, {d2})."]
            if s1 == s2 == "in first":
                opts.append(f"Both lead their divisions: the {C(t1)} ({r1}) in the {d1}, the {C(t2)} ({r2}) in the "
                            f"{d2}." if d1 != d2 else opts[0])
            if d1 == d2 and s1 == s2 == "tied for first":
                opts = [f"The {C(t1)} ({r1}) and {C(t2)} ({r2}) share first place in the {d1}.",
                        f"The {C(t1)} ({r1}) and {C(t2)} ({r2}) are tied for first in the {d1}.",
                        f"The {d1} lead is shared: the {C(t1)} at {r1}, the {C(t2)} at {r2}.",
                        f"It's a dead heat atop the {d1}: the {C(t1)} ({r1}) and the {C(t2)} ({r2})."]
            elif d1 == d2 and s1 == s2:
                opts = [f"In the {d1}, the {C(t1)} ({r1}) and {C(t2)} ({r2}) are both {s1}.",
                        f"The {C(t1)} ({r1}) and {C(t2)} ({r2}) are both {s1} in the {d1}.",
                        f"Both sit {s1} in the {d1}: the {C(t1)} ({r1}) and the {C(t2)} ({r2}).",
                        f"The {C(t1)} ({r1}) and {C(t2)} ({r2}) find themselves {s1} in the {d1}."]
            elif d1 == d2 and s1 != "in first" and s2 != "in first":
                opts = [f"In the {d1}, the {C(t1)} ({r1}) are {s1} and the {C(t2)} ({r2}) {s2}.",
                        f"The {C(t1)} improved to {r1}, {s1} in the {d1}; the {C(t2)} fell to {r2}, {s2}.",
                        f"The {C(t1)} ({r1}) are {s1} in the {d1}, the {C(t2)} ({r2}) {s2}.",
                        f"At {r1}, the {C(t1)} are {s1} in the {d1}. The {C(t2)} ({r2}) are {s2}."]
            elif d1 == d2:  # (one of them leads it)
                opts = [f"In the {d1}, the {C(t1)} ({r1}) are {s1} and the {C(t2)} ({r2}) {s2}.",
                        f"The {C(t1)} improved to {r1}, {short(s1)} in the {d1}; the {C(t2)} fell to {r2}, {short(s2)}.",
                        f"The {C(t1)} ({r1}) are {s1} in the {d1}, the {C(t2)} ({r2}) {s2}.",
                        f"At {r1}, the {C(t1)} are {s1} in the {d1}. The {C(t2)} ({r2}) are {s2}."]
            text.append(v(*opts))
        elif bits:
            t1, r1, s1, d1 = bits[0]
            text.append(v(f"The {C(t1)} ({r1}) are {s1} in the {d1}.", f"At {r1}, the {C(t1)} are {s1} in the {d1}.",
                          f"That leaves the {C(t1)} at {r1}, {s1.replace('in first', 'first')} in the {d1}.",
                          f"The {C(t1)} are {r1}, {s1} in the {d1}.", f"In the {d1}, the {C(t1)} ({r1}) are {s1}.",
                          f"Standings check: the {C(t1)}, {r1}, {s1} in the {d1}."))
    if user is not None and user in (win, lose):
        weight += 2.0
    # (the same club opening sentences back to back: "Minnesota ... Minnesota ...": the second by its nickname, when
    # its verb reads the same for a plural)
    sents = [z for t_ in text for z in re.split(r"(?<=\.) (?=[A-Z])", t_)]
    prev_ = None
    for i_, z in enumerate(sents):
        who_ = next((t_ for t_ in (win, lose) if z.startswith(cap(c(t_)) + " ")), None)
        if who_ is not None and who_ == prev_ and not c(who_).startswith("the "):
            verb_ = z[len(cap(c(who_))) + 1:].split(" ")[0]
            if verb_.endswith("ed") or verb_ in ("won", "had", "took", "made", "got", "went", "hit", "beat", "scored",
                                                 "piled", "pounded", "scratched", "managed", "kicked", "swept", "split",
                                                 "finished", "completed"):
                nxt_ = sents[i_ + 1] if i_ + 1 < len(sents) else ""
                sents[i_] = ("They " if nxt_.startswith(f"The {C(who_)}") else f"The {C(who_)} ") + z[len(cap(c(who_))) + 1:]
                who_ = None
        prev_ = who_
    for i_ in range(len(sents) - 1):  # ("The Cubs finished off the sweep. The Cubs (3-0) are ...": "They" first)
        for t_ in (win, lose):
            nm_ = f"The {C(t_)} "
            o_ = lose if t_ == win else win
            if i_ and (C(o_) in sents[i_ - 1] or c(o_) in sents[i_ - 1] or cap(c(o_)) in sents[i_ - 1]):
                continue  # ("Washington had more hits. They have won four in a row": whose streak?)
            if sents[i_].startswith(nm_) and sents[i_ + 1].startswith(nm_) and "(" not in sents[i_][:len(nm_) + 2]:
                sents[i_] = "They " + sents[i_][len(nm_):]
    return dict(game=g, win=win, lose=lose, head=head, body=" ".join(sents), weight=weight, gotd=False,
                mine=user in (win, lose))


# ---- the page ---------------------------------------------------------------------------------------------------
# laid out like a baseball site's front page from 2006: a charcoal bar with the wordmark, a gray bar of sections
# with the Team Sites list, three columns (scores and your club / the top story, standings and matchups / a navy
# rail of headlines), boxes headed in blue with an orange chevron, Tahoma and Verdana at 11 pixels
CSS = """
*{box-sizing:border-box}
body{margin:0;background:#fff;color:#000;font:11px/1.35 Verdana,Tahoma,Arial,Helvetica,sans-serif}
a{color:#00c;text-decoration:none}a:hover{text-decoration:underline}
.wrap{max-width:1000px;margin:0 auto;background:#fff}
.util{height:26px;display:flex;justify-content:flex-end;align-items:center;gap:14px;padding:0 10px;font:10px Tahoma,Arial,sans-serif;color:#666}
.util b{color:#000}
.bar{background:#333;height:72px;display:flex;justify-content:space-between;position:relative}
.mark{width:390px;height:52px;margin-top:14px;background:repeating-linear-gradient(115deg,#093e9c 0 18px,#0b47b0 18px 22px);
 border-top:1px solid #4c78cf;border-bottom:1px solid #001f63;display:flex;align-items:center;padding-left:8px;position:relative}
.mark img{width:78px;height:78px;margin:-10px 6px -16px 0;filter:drop-shadow(2px 3px 2px rgba(0,0,0,.6))}
.mark b{display:block;font:italic 900 27px/1 'Arial Black',Arial,sans-serif;color:#fff;letter-spacing:-1px;text-shadow:2px 2px 0 #001a55}
.mark span{display:block;font:bold 10px Tahoma,sans-serif;color:#fc3;text-transform:uppercase;letter-spacing:2px;margin-top:2px}
.recap{padding:8px 0;border-top:1px dotted #aaa}.recap:first-child{border:0}
.recap table.line{width:auto;background:#fff;border:1px solid #bbb;margin-bottom:5px}
.recap td{border:0;padding:2px 5px;text-align:center}.recap td:first-child{text-align:left;min-width:62px}
.recap .w td{font-weight:bold}.recap th{background:#dcdcdc;border:0;text-align:center;padding:2px 5px}
.recap th:first-child{text-align:left}.recap .rhe{border-left:1px solid #bbb}
.recap b{display:block;font:bold 13px Arial,Helvetica,sans-serif;color:#006;margin-bottom:2px}
.recap p{margin:0}
.gotd{background:#fff7c8;margin:0 -7px;padding:8px 7px}
a.fs{font:bold 10px Tahoma,sans-serif;color:#c60;white-space:nowrap}
.art{padding:10px 14px 14px;max-width:660px}.art p{font:13px/1.55 Georgia,'Times New Roman',serif;margin:0 0 10px}
.arthead{display:flex;gap:12px;align-items:center;border-bottom:1px solid #ccc;padding-bottom:8px;margin-bottom:10px}
.arthead .lgb{flex:none}.art h1{font:bold 22px/1.15 Arial,Helvetica,sans-serif;color:#000;margin:3px 0 4px}
.art .dek{font:italic 13px Georgia,serif;color:#555;margin:0}
.art h2{font:bold 13px Arial,Helvetica,sans-serif;color:#006;margin:14px 0 5px;text-transform:uppercase;letter-spacing:.5px}
.art h3{font:bold 13px Arial,Helvetica,sans-serif;color:#000;margin:20px 0 6px}
.art .items p{margin-bottom:6px}
.boxes{display:grid;grid-template-columns:1fr 1fr;gap:8px 12px;margin-bottom:10px}
table.box{width:100%;background:#fff;border:1px solid #bbb;font-size:10px}table.box td,table.box th{padding:2px 4px;text-align:center;border:0}
table.box td:first-child,table.box th:first-child{text-align:left;white-space:nowrap}table.box th{background:#dcdcdc}
table.box .tot td{border-top:1px solid #bbb;font-weight:bold}table.years{width:100%}table.years th,table.years td{text-align:left;padding:3px 6px}.boxnote{margin:3px 0 0;font-size:10px}
@media (max-width:640px){.boxes{grid-template-columns:1fr}}.art ul.list li{font:12px/1.5 Georgia,serif}
.art table.line{width:auto;background:#fff;border:1px solid #bbb;margin:0 0 10px}
.art table.line td{border:0;padding:2px 5px;text-align:center}.art table.line td:first-child{text-align:left;min-width:62px}
.art table.line .w td{font-weight:bold}.art table.line th{background:#dcdcdc;border:0;text-align:center;padding:2px 5px}
.art table.line th:first-child{text-align:left}.art table.line .rhe{border-left:1px solid #bbb}
@media (max-width:640px){.art{padding:8px}.art h1{font-size:19px}.art table.line{font-size:10px}}
.gotd .kick{display:block;font:bold 9px Tahoma,sans-serif;color:#c00;text-transform:uppercase;letter-spacing:1px}
.gotd b{font-size:16px}
a.score{display:block;color:#000;text-decoration:none}a.score:hover{border-color:#00c}
.dpane{display:none}.dpane.on{display:block}
.lpane{display:none}.lpane.on{display:block}
.awpane{display:none}.awpane.on{display:block}ol.race li.out{opacity:.6}ol.race{margin:0;padding-left:22px}ol.race li{padding:4px 0;border-bottom:1px solid #ddd}
.tfilter{margin:6px 0 10px;display:flex;flex-wrap:wrap;gap:6px;align-items:center}.tfilter select{font:11px Verdana,sans-serif}
.tk button{border:1px solid #999;background:#fff;font:bold 11px Tahoma,Arial,sans-serif;color:#00c;padding:2px 6px;cursor:pointer}
.tk button.on{background:#212c5d;color:#fff;border-color:#212c5d}
.tday h3{font:bold 12px Arial,Helvetica,sans-serif;color:#333;background:#dcdcdc;margin:8px 0 2px;padding:3px 6px}
.spane{display:none}.spane.on{display:block;overflow-x:auto}
.atgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px 20px}.atgrid b{display:block;margin:6px 0 2px}tr.retired td{color:#777}
table.stats th{cursor:pointer;white-space:nowrap}table.stats th.sorted{background:#dcdcdc}
table.stats td:nth-child(2),table.stats th:nth-child(2),table.stats td:nth-child(3),table.stats th:nth-child(3){text-align:left}
#stats tr.nq{display:none}#stats.all tr.nq{display:table-row}#stats tr.nq td{color:#777}
a.more2{display:block;text-align:right;padding:0 7px 6px;font-weight:bold}
.teampage{display:none;padding:6px 4px 0}
img.face{width:96px;height:96px;object-fit:cover;border:1px solid #c9d3e3;background:#e8edf5;margin-right:10px;flex:none}
table.res tr.me td{background:#fff6c8;font-weight:bold}
table.st td+td,table.st th+th{text-align:center}table.st td:first-child{width:55%}
.bracket{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px;align-items:center}
.bcol{display:flex;flex-direction:column;gap:10px;justify-content:space-around;height:100%}
.pbox{display:block;border:1px solid #c9d3e3;background:#f6f8fc;padding:4px 6px;color:#000;text-decoration:none}
.pbox.tbd{background:#fafafa;color:#888;border-style:dashed}
.pbox .pt{display:block;font-weight:bold;font-size:11px;color:#1f4e9c;margin-bottom:2px}
.pbox .pr{display:flex;justify-content:space-between;font-size:12px;padding:1px 0}
.pbox .pr.w{font-weight:bold}.pbox .pr.out{color:#888}.pbox .pr.out a{color:#888}
table.pbrief th{text-align:left;padding-top:5px;color:#1f4e9c}table.pbrief tr.w td{font-weight:bold}
table.pbrief tr.out td,table.pbrief tr.out a{color:#888}table.pbrief td:nth-child(2){text-align:right;padding:0 6px}
@media (max-width:700px){.bracket{grid-template-columns:1fr 1fr}}
#issues{display:flex;gap:10px;align-items:center}#issues select{font:10px Tahoma,Arial,sans-serif;max-width:190px}
#issues a b{color:#c8102e}
.sched{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:4px 14px}.sched h3{margin:6px 0 2px;font-size:13px}
.sched tr.later td{color:#666}table.ser th{text-align:left}table.ser td:nth-child(n+2){text-align:center}table.ser th:nth-child(n+2){text-align:center}
.mv{font-size:9px;color:#888;white-space:nowrap}.mv.up{color:#1a7f37}.mv.dn{color:#c8102e}
table.pwr td.rk{font-weight:bold;text-align:right}#powerbox table.pwr td:nth-child(3){text-align:left;width:62%}#powerbox table.pwr td:nth-child(4){text-align:right}table.pwr td.note{text-align:left;color:#444;max-width:330px}
.races{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:10px}.races h3{margin:4px 0;font-size:13px}
.career td,.career th{text-align:right}.career td:nth-child(-n+2),.career th:nth-child(-n+2){text-align:left}
.career .tot td{font-weight:bold;border-top:2px solid #999}
.teampage .mb{overflow-x:auto}.teampage .back{display:inline-block;margin:2px 0 8px;font-weight:bold}
.thead{display:flex;gap:14px;align-items:center}.thead .lgb{float:none;margin:0;flex:none}
.thead h1{font:bold 24px Arial,Helvetica,sans-serif;color:#006;margin:0 0 4px}.thead p{margin:2px 0}
.roster td:nth-child(n+3),.roster th:nth-child(n+3){text-align:right}.roster{margin-bottom:8px}
.roster td:nth-child(2),.roster th:nth-child(2){text-align:left;width:40%}
.res td{text-align:left}.res td:last-child{text-align:right}.res td:first-child{width:22%}
.res .w{color:#060;font-weight:bold}.res .l{color:#a00;font-weight:bold}
@media (max-width:760px){.teampage .pair{flex-direction:column}}.lt button{font-size:11px;padding:3px 2px}
.subtabs.lt{padding:4px 0 0}.subtabs.lt button{padding:0 3px}
#leaders0 td,#leaders1 td{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:130px}
.top{display:flex;align-items:flex-start;padding:8px 10px 0 0;font:bold 11px Tahoma,Arial,sans-serif}
.top a{color:#fff;padding:0 9px;border-left:1px solid #777}.top a:first-child{border:0}.top a:hover{color:#fc3;text-decoration:none}
.sub{height:24px;background:linear-gradient(#e2e2e2,#b9b9b9);border-bottom:1px solid #888;display:flex;align-items:center;font:bold 11px Tahoma,Arial,sans-serif}
.sub>a{color:#006;padding:0 9px;border-left:1px solid #999}
.teams{position:relative;height:100%}
.teams>button{height:100%;border:0;background:linear-gradient(#5a5a5a,#2a2a2a);color:#fff;font:bold 11px Tahoma,Arial,sans-serif;padding:0 26px 0 12px;cursor:pointer;position:relative}
.teams>button:after{content:"";position:absolute;right:10px;top:9px;border:4px solid transparent;border-top-color:#fff}
.drop{display:none;position:absolute;z-index:5;left:0;top:24px;background:#fff;border:1px solid #666;box-shadow:2px 2px 4px rgba(0,0,0,.35);width:300px;padding:6px 0}
.teams:hover .drop,.teams:focus-within .drop{display:flex}
.drop div{flex:1;padding:0 6px}.drop div+div{border-left:1px solid #ccc}
.drop a{display:block;padding:3px 4px;color:#006;font:bold 11px Tahoma,Arial,sans-serif}.drop a:hover{background:#eef}
.drop small{display:block;color:#999;font:bold 9px Tahoma,sans-serif;text-transform:uppercase;padding:0 4px 3px}
.cols{display:flex;align-items:flex-start;gap:6px;padding:6px 0 0 4px}
.left{width:180px;flex:none}.mid{flex:1;min-width:0}
.rail{width:316px;flex:none;background:#1a2964;align-self:stretch;padding:8px 6px 12px;margin-left:auto}
.mod{border:1px solid #b2b2b2;border-top:0;border-radius:6px 6px 3px 3px;background:#f2efef;margin-bottom:6px;overflow:hidden}
.mh{position:relative;background:linear-gradient(#2c58b8 0,#214498 15%,#212c5d 55%,#283879 100%);color:#fff;
 font:15px/21px Impact,'Arial Narrow',Arial,sans-serif;letter-spacing:.6px;text-transform:uppercase;padding:0 8px 0 22px;
 text-shadow:1px 1px 0 #000;border-radius:6px 6px 0 0;height:22px;white-space:nowrap;overflow:hidden}
.mh:before{content:"";position:absolute;left:8px;top:5px;width:8px;height:12px;background:#f8aa34;
 clip-path:polygon(0 0,45% 0,100% 50%,45% 100%,0 100%,55% 50%)}
.mh .r{position:absolute;right:8px;top:0;font:bold 10px/22px Tahoma,Arial,sans-serif;letter-spacing:0;text-transform:none;color:#f8aa34;text-shadow:none}
.mb{padding:6px 7px}
.pair{display:flex;gap:6px}.pair>.mod{flex:1;min-width:0}
.pair>.stack{flex:1;min-width:0;display:flex;flex-direction:column;gap:6px}.stack>.mod{margin:0}
.lg{display:inline-block;width:16px;height:16px;margin-right:4px;vertical-align:-4px;background:center/contain no-repeat}
.lgb{float:left;width:100px;height:100px;margin:2px 10px 4px 0;background:center/contain no-repeat}
.kind{font:bold 9px Tahoma,Arial,sans-serif;color:#c00;text-transform:uppercase}
.date{color:#666;font-size:10px}.mk{color:#666;font-size:11px;margin-right:1px}
.lead h1{font:bold 19px/1.15 Arial,Helvetica,sans-serif;color:#006;margin:3px 0 5px}
.lead p{font-size:12px;margin:0 0 6px}
.more{clear:both;border-top:1px solid #ccc;margin-top:6px;padding-top:5px;display:grid;grid-template-columns:1fr 1fr;gap:4px 8px}
.more a{font-weight:bold}
.heads{list-style:none;margin:0;padding:0}.heads li{padding:6px 0;border-top:1px dotted #aaa}.heads li:first-child{border:0}
.heads b{display:block;font:bold 13px Arial,Helvetica,sans-serif;color:#006;margin:1px 0 2px}
.heads p{margin:0}
.mine{background:#fff7c8}
.tabs{display:flex;background:#cac9cf}.tabs button{flex:1;border:0;background:none;font:bold 12px Arial,sans-serif;color:#00c;padding:4px;cursor:pointer}
.tabs button.on{background:#f2efef;color:#006}
.tabs button.on:after{content:"";display:inline-block;margin-left:5px;border:4px solid transparent;border-top-color:#c00;vertical-align:-1px}
.subtabs{text-align:center;padding:5px 0 2px}.subtabs button{border:0;background:none;font:12px Arial,sans-serif;color:#00c;padding:0 5px;cursor:pointer}
.subtabs button.on{font-weight:bold;color:#006}
.pane{display:none}.pane.on{display:block}
table{width:100%;border-collapse:collapse;font-size:11px}
th{font:bold 10px Tahoma,Arial,sans-serif;color:#333;text-align:right;padding:3px 4px;border-bottom:1px solid #999}
td{padding:3px 4px;border-bottom:1px solid #ddd;text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}
td a{color:#000}
.scores{display:grid;grid-template-columns:1fr 1fr;gap:4px}.score{border:1px solid #bbb;background:#fff}
.score div{display:flex;justify-content:space-between;padding:1px 4px}.score .w{font-weight:bold}
.score .st{background:#dcdcdc;color:#333;font:bold 9px Tahoma,sans-serif;text-transform:uppercase;padding:1px 5px}
.match{padding:4px 0;border-bottom:1px solid #ddd}.match:last-child{border:0}
.list{list-style:none;margin:0;padding:0}.list li{padding:4px 0;border-bottom:1px solid #ddd}
.list li:last-child{border:0}
.grades{margin:2px 0 4px}.gr{display:inline-block;margin:0 8px 4px 0;padding:2px 8px 2px 2px;border-radius:3px;
background:#fff;border:1px solid #ccc;font:12px Arial,Helvetica,sans-serif;color:#333}
.gr b{display:inline-block;min-width:22px;text-align:center;padding:1px 4px;margin-right:4px;border-radius:2px;color:#fff;
background:#777}.gA b{background:#1f7a32}.gB b{background:#3d6fb4}.gC b{background:#b8860b}.gD b,.gF b{background:#b22222}
details.minors{margin-top:6px;border-top:1px solid #ddd}
details.minors summary{cursor:pointer;list-style:none;padding:5px 0;font-weight:bold}
details.minors summary::-webkit-details-marker{display:none}
details.minors summary span{font-weight:normal;color:#1a4c9c;margin-left:6px}
details.minors .h,details.minors[open] .s{display:none}details.minors[open] .h{display:inline}
.big{font-size:13px;font-weight:bold}
.rail .mod{background:none;border:0;margin-bottom:10px}
.rail .mh{background:none;border-radius:0;padding-left:16px}.rail .mh:before{left:2px}
.rail ul{list-style:none;margin:0;padding:0;border:1px solid #131925;border-width:1px 0}
.rail li{background:#445a83;border-bottom:1px solid #131925;border-top:1px solid #5b709a;color:#fff;padding:3px 8px 3px 18px;position:relative;font:11px/1.35 Verdana,Arial,sans-serif}
.rail li:before{content:"";position:absolute;left:8px;top:8px;width:4px;height:4px;background:#fff;border-radius:2px}
.rail li a{color:#fff}.rail li .date{color:#c7ceda}
.rail li.mine{background:#6b5a1e}
.rail .x{display:block;color:#f8aa34;font:bold 11px Tahoma,Arial,sans-serif;padding:5px 8px 0}
.foot{margin-top:12px;border-top:1px solid #ccc}
.foot .links{background:#ccc;text-align:center;padding:4px;font:11px Tahoma,Arial,sans-serif}
.foot .links a{color:#006;margin:0 14px}
.foot .fine{background:#000;color:#aaa;font:10px Tahoma,Arial,sans-serif;padding:10px 14px}
@media (max-width:760px){.wrap{width:auto}.cols{flex-direction:column;align-items:stretch;padding:6px}.mid{order:-1}.left,.mid,.rail{width:auto;margin:0}
 .bar{height:auto;flex-direction:column}.mark{width:auto;margin:0;height:58px}.mark img{width:50px;height:50px;margin:0 6px 0 0}.top{flex-wrap:wrap;padding:6px}.top a{padding:2px 6px}
 .pair{flex-direction:column}.util{display:none}.sub{overflow-x:auto;white-space:nowrap}.lgb{width:72px;height:72px}}
"""

AP_MONTHS = ("Jan.", "Feb.", "March", "April", "May", "June", "July", "Aug.", "Sept.", "Oct.", "Nov.", "Dec.")

SCRIPT = """
var AW={awf:[0,0],awp:[0,0],asv:[0,0]};function pickaw(g,l,c){if(l!==null)AW[g][0]=l;if(c!==null)AW[g][1]=c;
 tab(g+'l',AW[g][0]);tab(g+'c',AW[g][1]);document.querySelectorAll('.awpane.'+g).forEach(function(p){
 p.classList.toggle('on',p.id==g+AW[g][0]+AW[g][1]);});}
var TK='all';function pickT(k){TK=k;tab('tk',k);filterT();}
function filterT(){var t=document.getElementById('tteam').value,any=false;
 document.querySelectorAll('#tlist .tday').forEach(function(d){var shown=0;
  d.querySelectorAll('li').forEach(function(li){var ok=(TK=='all'||li.dataset.k==TK)&&(!t||li.dataset.t.indexOf(' '+t+' ')>=0);
   li.style.display=ok?'':'none';if(ok)shown++;});d.style.display=shown?'':'none';if(shown)any=true;});
 document.getElementById('tnone').style.display=any?'none':'';}
var SS=[0,0];function pickstats(l,k){if(l!==null)SS[0]=l;if(k!==null)SS[1]=k;tab('sl',SS[0]);tab('sk',SS[1]);
 document.querySelectorAll('.spane').forEach(function(p){p.classList.toggle('on',p.id=='sp'+SS[0]+SS[1]);});}
function renumber(){document.querySelectorAll('table.stats tbody').forEach(function(tb){var n=0,h=tb.parentNode.tHead;
 if(!h||!h.rows[0]||h.rows[0].cells[0].textContent!='#')return;
 [].forEach.call(tb.rows,function(r){if(getComputedStyle(r).display!='none')r.cells[0].textContent=++n;});});}
function sortT(th){var tb=th.closest('table').tBodies[0],i=[].indexOf.call(th.parentNode.children,th);if(i==0)return;
 var down=th.dataset.dir!='down';[].forEach.call(th.parentNode.children,function(x){delete x.dataset.dir;x.classList.remove('sorted');});
 th.dataset.dir=down?'down':'up';th.classList.add('sorted');var text=i<=2;
 var rows=[].slice.call(tb.rows).sort(function(a,b){var x=a.cells[i].dataset.v,y=b.cells[i].dataset.v;
  var c=text?(x<y?-1:x>y?1:0):(+x-+y);return text?(down?c:-c):(down?-c:c);});
 rows.forEach(function(r){tb.appendChild(r);});renumber();}
function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function tm(i,txt){return i<0?esc(txt):"<a href='#team-"+i+"'><i class='lg lg"+i+"'></i>"+esc(txt)+"</a>";}
function ty(i,y){var tt=TT[i]||['?',-1];return "<a href='#ty-"+i+"-"+y+"'>"+(tt[1]>=0?"<i class='lg lg"+tt[1]+"'></i>":"")+esc(tt[0])+"</a>";}
function showTeamYear(arg){var el=document.getElementById('playerpage'),a=arg.split('-'),ti=+a[0],y=+a[1],tt=TT[ti]||['?',-1],h=[];
 // the 30 big-league clubs come first in TT (a farm club: its city, and its big-league club)
 var club=tt[1]>=0&&document.querySelector('#team-'+tt[1]+' h1'),name=ti<30&&club?club.textContent:tt[0];
 h.push("<a class=back href='#top'>&lsaquo; Back to the front page</a>");
 h.push("<div class=mod><div class=mh>"+esc(name)+", "+y+"</div><div class='mb thead'>"+(tt[1]>=0?"<i class='lgb lg"+tt[1]+"b'></i>":"")+
  "<div><h1>"+esc(name)+"</h1><p class=big>The "+y+" season"+(ti>=30&&club?" &middot; "+tm(tt[1],club.textContent)+" farm club":"")+"</p>"+
  "<p class=date>Players who've since retired or left the league are no longer in the save, so this list isn't the full roster.</p></div></div></div>");
 var bat=[],pit=[];
 Object.keys(PD).forEach(function(k){var p=PD[k];p.rows.forEach(function(r){if(r[0]!=y||r[1]!=ti)return;
  if(r.length==13){if(p.b)bat.push([k,p,r]);}else if(!p.b||r[2])pit.push([k,p,r]);});});
 function r3(v){return v.toFixed(3).replace(/^0/,'');}
 function pl(k,p){return "<a class=pl href='#p-"+k+"'>"+esc(p.n)+"</a>";}
 if(bat.length){bat.sort(function(a,b){return b[2][2]-a[2][2];});
  var t=["<div class=mod><div class=mh>Hitting</div><div class=mb><table class=career><tr><th>Player</th><th>Pos</th><th>AB</th><th>H</th><th>HR</th><th>RBI</th><th>R</th><th>SB</th><th>BB</th><th>SO</th><th>AVG</th><th>OPS</th></tr>"];
  bat.forEach(function(x){var r=x[2],known=r[8]+r[9]+r[10]+r[11]>0||!r[3],ops='&ndash;';
   if(known&&r[2])ops=r3((r[3]+r[8])/(r[2]+r[8]+r[11])+r[10]/r[2]);
   t.push('<tr><td>'+pl(x[0],x[1])+'</td><td>'+esc(x[1].pos||'')+'</td>');
   for(var j=2;j<10;j++)t.push('<td>'+(j>=8&&!known?'&ndash;':r[j])+'</td>');
   t.push('<td>'+(r[2]?r3(r[3]/r[2]):'&ndash;')+'</td><td>'+ops+'</td></tr>');});
  t.push('</table></div></div>');h.push(t.join(''));}
 if(pit.length){pit.sort(function(a,b){return b[2][6]-a[2][6];});
  var t=["<div class=mod><div class=mh>Pitching</div><div class=mb><table class=career><tr><th>Player</th><th>Pos</th><th>G</th><th>W</th><th>L</th><th>SV</th><th>IP</th><th>ER</th><th>SO</th><th>BB</th><th>ERA</th></tr>"];
  pit.forEach(function(x){var r=x[2];t.push('<tr><td>'+pl(x[0],x[1])+'</td><td>'+esc(x[1].pos||'')+'</td>');
   for(var j=2;j<10;j++)t.push('<td>'+(j==6?Math.floor(r[j]/3)+'.'+r[j]%3:r[j])+'</td>');
   t.push('<td>'+(r[6]?(27*r[7]/r[6]).toFixed(2):'&ndash;')+'</td></tr>');});
  t.push('</table></div></div>');h.push(t.join(''));}
 if(!bat.length&&!pit.length)h.push("<div class=mod><div class=mb><p>None of that season's players are in the save any more.</p></div></div>");
 el.innerHTML=h.join('');return el;}
function noface(im){var t=im.getAttribute('data-t');if(t>=0){var i=document.createElement('i');i.className='lgb lg'+t+'b';im.replaceWith(i);}else im.remove();}
function showPlayer(k){var el=document.getElementById('playerpage'),p=PD[k],h=[];
 h.push("<a class=back href='#top'>&lsaquo; Back to the front page</a>");
 if(!p){el.innerHTML=h.join('')+"<p>No page for that player.</p>";return el;}
 var now=NOW;
 h.push("<div class=mod><div class=mh>"+esc(p.n)+"</div><div class='mb thead'>"+(p.ph!=null&&FACES!=null?"<img class=face alt='' data-t='"+p.t+"' src='"+FACES+p.ph+".webp' onerror='noface(this)'>":(p.t>=0?"<i class='lgb lg"+p.t+"b'></i>":""))+
  "<div><h1>"+esc(p.n)+"</h1><p class=big>"+esc(p.pos)+(p.t>=0?(p.pos?" &middot; ":"")+tm(p.t,document.querySelector('#team-'+p.t+' h1').textContent)+(p.f?" ("+esc(p.f)+")":""):"")+
  "</p><p>"+p.bio+"</p>"+(p.ms&&p.ms.length?"<p><b>Milestone watch:</b> "+p.ms.map(esc).join(" &middot; ")+"</p>":"")+"</div></div></div>");
 if(p.status&&p.status.length){h.push("<div class=mod><div class=mh>Status</div><div class=mb><ul class=list>");
  p.status.forEach(function(x){h.push("<li><b>"+esc(x[0])+":</b> "+esc(x[1])+"</li>");});h.push("</ul></div></div>");}
 var head=p.b?['Year','Team','AB','H','HR','RBI','R','SB','BB','SO','AVG','OBP','SLG','OPS','OPS+']:['Year','Team','G','W','L','SV','IP','ER','SO','BB','ERA','ERA+'];
 var t=["<div class=mod><div class=mh>"+(p.b?'Batting':'Pitching')+" by season</div><div class=mb><table class=career><tr>"];
 head.forEach(function(x){t.push('<th>'+x+'</th>');});t.push('</tr>');var tot=[],full=true,n=0;
 function cell(r,j){return !p.b&&j==6?Math.floor(r[j]/3)+'.'+r[j]%3:r[j];}
 function r3(v){return v.toFixed(3).replace(/^0/,'');}
 function rates(r,known){if(!p.b)return '<td>'+(r[6]?(27*r[7]/r[6]).toFixed(2):'&ndash;')+'</td>';
  var avg=r[2]?r3(r[3]/r[2]):'&ndash;';if(!known||!r[2])return '<td>'+avg+'</td><td>&ndash;</td><td>&ndash;</td><td>&ndash;</td>';
  var ob=(r[3]+r[8])/(r[2]+r[8]+r[11]),sl=r[10]/r[2];return '<td>'+avg+'</td><td>'+r3(ob)+'</td><td>'+r3(sl)+'</td><td>'+r3(ob+sl)+'</td>';}
 var last=p.b?10:10;
 p.rows.forEach(function(r){if((r.length==13)!=!!p.b)return;var plus=r[r.length-1];n++;var cls=r[0]==now?" class=mine":"",tt=TT[r[1]]||['?',-1];
  var known=!p.b||(r[8]+r[9]+r[10]+r[11]>0)||!r[3];if(!known)full=false;
  t.push('<tr'+cls+'><td>'+r[0]+'</td><td>'+(r[0]<now?ty(r[1],r[0]):tm(tt[1],tt[0]))+'</td>');
  for(var j=2;j<r.length-1;j++){tot[j]=(tot[j]||0)+r[j];if(j<last)t.push('<td>'+(p.b&&j>=8&&!known?'&ndash;':cell(r,j))+'</td>');}
  t.push(rates(r,known)+'<td>'+(plus===null?(!p.b&&!r[7]&&r[6]?'&infin;':'&ndash;'):plus)+'</td></tr>');});
 if(p.car){var c=p.car,r;  // the whole career (the rows above are his last 16 seasons at most)
  if(p.b){r=[0,0,c[1],c[2],c[3],c[4],c[5],c[6]];t.push('<tr class=tot><td>Career</td><td>'+c[0]+' G</td>');
   for(var j=2;j<8;j++)t.push('<td>'+r[j]+'</td>');t.push('<td>&ndash;</td><td>&ndash;</td>'+rates(r,false)+'<td></td></tr>');}
  else{r=[0,0,c[0],c[1],c[2],c[3],c[4],c[5],c[6],c[7]];t.push('<tr class=tot><td>Career</td><td></td>');
   for(var j=2;j<10;j++)t.push('<td>'+cell(r,j)+'</td>');t.push(rates(r,true)+'<td></td></tr>');}}
 else if(n){t.push('<tr class=tot><td>Total</td><td></td>');for(var j=2;j<tot.length&&j<last;j++)t.push('<td>'+(p.b&&j>=8&&!full?'&ndash;':cell(tot,j))+'</td>');
  t.push(rates(tot,full)+'<td></td></tr>');}
 t.push('</table>'+(p.b&&!full?"<p class=date>BB, SO, OBP, SLG, OPS and OPS+ are kept for the seasons played in this dynasty only.</p>":"")+'</div></div>');h.push(t.join(''));
 if(p.gl&&p.gl.length){var hd=p.b?['AB','R','H','RBI','HR','BB','SO']:['IP','H','R','ER','BB','SO',''];
  h.push("<div class=mod><div class=mh>Game log</div><div class=mb><table><tr><th style='text-align:left'>Date</th><th style='text-align:left'>Opp</th><th style='text-align:left'>Result</th>"+hd.map(function(x){return '<th>'+x+'</th>';}).join('')+"</tr>");
  p.gl.forEach(function(r){h.push('<tr>'+r.map(function(c,i){return '<td'+(i<3?' style="text-align:left"':'')+'>'+c+'</td>';}).join('')+'</tr>');});
  h.push("</table><p class=date>The games with a box score, newest first.</p></div></div>");}
 if(p.ps){h.push("<div class=mod><div class=mh>Postseason</div><div class=mb><p>"+p.ps+"</p><p class=date>His postseason games with a box score, every year League News has kept.</p></div></div>");}
 if(p.ct&&p.ct.length){h.push("<div class=mod><div class=mh>Contracts</div><div class=mb><ul class=heads>"+p.ct.map(function(x){return '<li>'+x+'</li>';}).join('')+"</ul><p class=date>The deals League News has seen him sign.</p></div></div>");}
 if(p.hn&&p.hn.length){h.push("<div class=mod><div class=mh>Honors</div><div class=mb><ul class=heads>"+p.hn.map(function(x){return '<li>'+x+'</li>';}).join('')+"</ul></div></div>");}
 if(p.news.length){h.push("<div class=mod><div class=mh>In the news</div><div class=mb><ul class=heads>");
  p.news.forEach(function(n){h.push("<li><span class=kind>"+esc(n[1])+"</span> <span class=date>"+n[0]+"</span><b>"+esc(n[2])+"</b><p>"+esc(n[3])+"</p></li>");});
  h.push("</ul></div></div>");}
 el.innerHTML=h.join('');return el;}
function tab(g,i){document.querySelectorAll('[data-g="'+g+'"]').forEach(function(b){b.classList.toggle('on',b.dataset.i==i)});}
function pick(lg,dv){tab('lg',lg);tab('dv',dv);document.querySelectorAll('.pane').forEach(function(p){
 p.classList.toggle('on',p.id=='p'+lg+dv)});window._lg=lg;window._dv=dv;}
"""


BOX_POS = {1: "C", 2: "1B", 3: "2B", 4: "3B", 5: "SS", 6: "LF", 7: "CF", 8: "RF", 9: "DH"}


def box_html(bx, db, lg, PL):
    """a box score's tables: each club's hitters (the batting order and positions, when the game's box has
    them), then its pitchers; PL(key) links a player"""
    e = html.escape

    def who(r, t):
        pos = dict(bx.get("order", {}).get(t) or {}).get(r[0])
        return PL(r[0]) + (f" <span class=date>{BOX_POS[pos]}</span>" if pos in BOX_POS else "")
    h = ["<div class=boxes>"]
    for t in (bx["away"], bx["home"]):
        rows = bx["bat"].get(t, [])
        tot = [sum(r[i] for r in rows) for i in range(1, 8)]
        cell = (f"<table class=box><tr><th>{lg(t)}{e(db.club(t))}</th><th>AB</th><th>R</th><th>H</th>"
                 "<th>RBI</th><th>HR</th><th>BB</th><th>SO</th></tr>" + "".join(
                     f"<tr><td>{who(r, t)}</td>" + "".join(f"<td>{v}</td>" for v in r[1:8]) + "</tr>"
                     for r in rows) + "<tr class=tot><td>Totals</td>" +
                 "".join(f"<td>{v}</td>" for v in tot) + "</tr></table>")
        notes = []  # (under the table, as in a newspaper's box: 2B, 3B, HR, SB, E)
        for lab, i in (("2B", 8), ("3B", 9), ("HR", 5), ("SB", 10)):
            got = [(r[0], r[i]) for r in rows if len(r) > i and r[i]]
            if got:
                notes.append(f"<b>{lab}</b>: " + ", ".join(PL(k) + (f" {n}" if n > 1 else "") for k, n in got))
        errs = [(k, n) for k, n in (bx.get("err") or {}).get(t, []) if n]
        if errs:
            notes.append("<b>E</b>: " + ", ".join(PL(k) + (f" {n}" if n > 1 else "") for k, n in errs))
        h.append("<div>" + cell + ("<p class='date boxnote'>" + "; ".join(notes) + ".</p>" if notes else "") +
                 "</div>")
    for t in (bx["away"], bx["home"]):
        rows = bx["pit"].get(t, [])
        h.append(f"<table class=box><tr><th>{e(db.club(t))} pitching</th><th>IP</th><th>H</th><th>R</th>"
                 "<th>ER</th><th>BB</th><th>SO</th></tr>" + "".join(
                     f"<tr><td>{PL(r[0])}" + (f" ({r[7]})" if len(r) > 7 and r[7] else "") + "</td>"
                     f"<td>{r[1] // 3}.{r[1] % 3}</td>" + "".join(f"<td>{'&ndash;' if v is None else v}</td>"
                                                               for v in r[2:7]) +
                     "</tr>" for r in rows) + "</table>")
    h.append("</div>")
    if bx.get("source") == "saves":
        h.append("<p class=date>From your saves a day apart: the batting order and the pitchers' hits and runs "
                 "allowed aren't kept there.</p>")
    return "".join(h)


SUFFIXES = {"Jr.", "Jr", "Sr.", "Sr", "II", "III", "IV"}
PARTICLES = {"Lo", "De", "Del", "Della", "La", "Le", "Van", "Von", "Da", "Di", "Du", "St.", "Mac"}


def surname(n):
    """the last name, past a suffix: "Tony Armas Jr." -> "Armas" """
    w = (n or "").split()
    while len(w) > 1 and w[-1] in SUFFIXES:
        w.pop()
    if len(w) > 2 and w[-2] in PARTICLES:  # ("Paul Lo Duca" -> "Lo Duca")
        return f"{w[-2]} {w[-1]}"
    return w[-1] if w else ""


def box_stars(bx, PL, pn):
    """ "Uribe 3-4, HR, 3 RBI · Greinke 9 IP, 3 R, W": the game's best hitter and pitcher, short"""
    def last_name(k):
        return surname(pn(k) or "")
    bats = [r for rows in bx["bat"].values() for r in rows]
    pits = [r for rows in bx["pit"].values() for r in rows]
    out = []
    if bats:
        r = max(bats, key=lambda r: r[3] + 2 * r[5] + r[4] + 0.5 * r[2] - 0.1 * (r[1] - r[3]))
        if r[3] >= 2 or r[5] or r[4] >= 2:
            bits = [f"{r[3]}-{r[1]}"] + ([f"{r[5]} HR" if r[5] > 1 else "HR"] if r[5] else []) + (
                [f"{r[4]} RBI"] if r[4] else [])
            out.append(f"{PL(r[0], last_name(r[0]))} {', '.join(bits)}")
    if pits:
        r = max(pits, key=lambda r: r[1] + r[6] - 2 * r[4] - r[5] + (5 if len(r) > 7 and r[7] == "W" else 0))
        if r[1] >= 15:
            runs_ = r[3] if r[3] is not None else r[4]
            bits = [f"{r[1] // 3}{'.' + str(r[1] % 3) if r[1] % 3 else ''} IP",
                    f"{runs_} {'R' if r[3] is not None else 'ER'}"] + ([f"{r[6]} K"] if r[6] >= 5 else []) + (
                [r[7]] if len(r) > 7 and r[7] else [])
            out.append(f"{PL(r[0], last_name(r[0]))} {', '.join(bits)}")
    return " &middot; ".join(out)


_POSS_S = re.compile(r"\b([A-Z][A-Za-z.\-]*s(?:</a>|</b>)?)('|&#x27;|&#39;)s\b")  # (a linked name too: "Glaus</a>'s")


def ap_possessives(page):
    """AP style for a name ending in s: "Giles'", not "Giles's" (everywhere on the page: the player data's text too;
    nothing in the scripts' code is a capitalized word ending in s's)"""
    page = page.replace("Jr..", "Jr.").replace("Sr..", "Sr.")  # (a sentence ending in a name's "Jr.")
    page = page.replace("Sox's", "Sox'").replace("sox's", "sox'")  # (the Red Sox' and White Sox', as everywhere else in the paper)
    page = re.sub(r"\bwild card (race|spot|berth|lead|chase|standings|hunt|picture|leader|team|contender)",
                  r"wild-card \1", page)  # (a wild card; the wild-card race)
    return _ONE_S.sub(lambda m: (m.group(1) + _ONE_WORDS[m.group(2)]) if m.group(1) else
                      (m.group(3) + _ONE_WORDS[m.group(4)]), _POSS_S.sub(r"\1\2", page))


# (a count of one with a plural noun, wherever a sentence was built from a number: "1 home run", "one game")
_ONE_WORDS = {"home runs": "home run", "homers": "homer", "games": "game", "innings": "inning", "hits": "hit",
              "runs": "run", "errors": "error", "saves": "save", "wins": "win", "losses": "loss", "starts": "start",
              "walks": "walk", "strikeouts": "strikeout", "seasons": "season", "days": "day", "weeks": "week",
              "at-bats": "at-bat", "appearances": "appearance", "steals": "steal", "doubles": "double",
              "triples": "triple", "shutouts": "shutout", "years": "year"}
_ONE_S = re.compile(r"((?<![\d.,$/+-])1 )(" + "|".join(sorted(map(re.escape, _ONE_WORDS), key=len, reverse=True))
                    + r")\b|((?<!no )(?<!any)(?:\bone|\bOne) )(home runs|games|innings|seasons|weeks|at-bats|appearances|"
                    r"shutouts|years)\b")


def render(news):
    db = news["db"]
    e = html.escape
    used = {}  # team -> css class of its logo (each logo is in the page once, in its style)

    def lg(t, big=False):
        if t not in db.franchises:
            return ""
        k = (t, big)
        if k not in used:
            url = db.logo(t, big)
            used[k] = (f"lg{db.franchises.index(t)}{'b' if big else ''}", url) if url else None
        return f"<i class='{'lgb' if big else 'lg'} {used[k][0]}'></i>" if used[k] else ""
    fmt = lambda d: f"{d.strftime('%A, %B')} {d.day}, {d.year}"
    short = lambda d: f"{AP_MONTHS[d.month - 1]} {d.day}"
    user = news["user"]
    heads = news["headlines"]

    def gid(g):
        return f"g{g['day']}_{g['home'] & 0xFFFFFF:x}" + ("_2" if g.get("dh") == 2 else "")

    fr = {t: i for i, t in enumerate(db.franchises)}
    need = set()  # the players linked to: each gets a page (player_data)

    def pn(k):
        return news["names"].get(k) or db.name(k) or ""

    def abbrev(full):
        first, _, rest = full.partition(" ")
        return f"{first[0]}. {rest}" if rest and first else full

    def PL(k, text=None):
        need.add(k)
        return f"<a class=pl href='#p-{k:x}'>{e(text or pn(k) or '?')}</a>"

    box_tables = lambda bx: box_html(bx, db, lg, PL)
    stars = lambda bx: box_stars(bx, PL, pn)
    last_of = lambda k: (pn(k) or "?").split(" ", 1)[-1]

    def TM(t, text=None):
        return f"<a href='#team-{fr[t]}'>{e(text or db.club(t))}</a>" if t in fr else e(text or db.club(t))

    def linkify(text, players=(), teams=()):
        """text with the clubs' full names and the players' names linked to their pages"""
        subs = {}
        for t in teams:
            t = db.org_of.get(t, t)
            if t in fr:
                subs[e(db.full(t))] = f"<a href='#team-{fr[t]}'>{e(db.full(t))}</a>"
        for k in players:
            n = pn(k)
            if n:
                need.add(k)
                subs[e(n)] = f"<a class=pl href='#p-{k:x}'>{e(n)}</a>"
        t = e(text)
        if not subs:
            return t
        rx = re.compile("|".join(re.escape(x) for x in sorted(subs, key=len, reverse=True)))
        return rx.sub(lambda m: subs[m.group(0)], t)

    def story(h):
        """the story's text, its names linked, and a link to its article when it has one"""
        return linkify(h["body"], h.get("players", ()), list(h.get("raw_teams", ())) + list(h.get("teams", ()))) + (
            f" <a class=fs href='#{h['art']}'>Full story &rsaquo;</a>" if h.get("art") else "")

    def headline(h):
        """the story's headline, linked to its article when it has one"""
        return f"<a href='#{h['art']}'>{e(h['head'])}</a>" if h.get("art") else e(h["head"])

    def rail_link(h):
        """a headline in the side rail: to its story's page, else to the player's page (a roster move, an injury)"""
        if h.get("art"):
            return headline(h)
        ks = [k for k in h.get("players", ()) if isinstance(k, int)]
        if ks:
            need.add(ks[0])
            return f"<a href='#p-{ks[0]:x}'>{e(h['head'])}</a>"
        return e(h["head"])

    def line_table(g):
        """a game's line score: the innings (the 9th to the last together in a long game), R, H, E"""
        inn = f"/{g['innings']}" if g["innings"] > 9 else ""
        extra = g["innings"] > 9
        win = g["away"] if g["ar"] > g["hr"] else g["home"]
        rows = ""
        for t, rr, hh, ee, line in ((g["away"], g["ar"], g["ah"], g["ae"], g["aline"]),
                                    (g["home"], g["hr"], g["hh"], g["he"], g["hline"])):
            line = list(line or [0] * 9) + [0] * max(0, 9 - len(line or []))
            shown = line[:8] + [rr - sum(line), line[8]] if extra else list(line)
            if t == g["home"] and not extra and g["hr"] > g["ar"] and sum(line[:8]) > g["ar"]:
                shown[8] = "x"  # (ahead after the top of the 9th: no bottom of it)
            cells = "".join(f"<td>{v}</td>" for v in shown)
            rows += (f"<tr class={'w' if t == win else ''}><td>{lg(t)}{TM(t, db.short(t))}</td>{cells}"
                     f"<td class=rhe>{rr}</td><td>{hh}</td><td>{ee}</td></tr>")
        heads_ = "".join(f"<th>{k}</th>" for k in range(1, 9)) + (
            (f"<th>9{'-' + str(g['innings'] - 1) if g['innings'] > 10 else ''}</th><th>{g['innings']}</th>")
            if extra else "<th>9</th>")
        return (f"<table class=line><tr><th>Final{inn}</th>{heads_}<th class=rhe>R</th><th>H</th><th>E</th></tr>"
                f"{rows}</table>")
    post = news["postseason"]
    out = ["<!doctype html><html lang=en><head><meta charset=utf-8>",
           "<meta name=viewport content='width=device-width,initial-scale=1'>",
           f"<title>MVP Baseball League News: {e(news['name'])}</title><style>{CSS}{TRADE_CSS}</style></head><body><div class=wrap>",
           f"<div class=util><span>{e(news['name'])} &middot; {e(news['kind'])}</span>"
           + "<span id=issues></span>"
           + (f"<b>{fmt(news['today'])}</b>" if news["today"] else "") + "</div>",
           # the badge and title: back to the front page, as on a newspaper's site
           "<div class=bar><a class=mark href='#top' title='Front page' style='color:inherit;text-decoration:none'>"
           + (f"<img src='{db.badge()}' alt=''>" if db.badge() else "")
           + "<div><b>MVP Baseball</b><span>League News</span></div></a>"
           # (the top bar: the pages looked at now and then; the gray bar under it, beside Team Sites: the ones
           # used most. No link in both)
           "<div class=top>"
           + ("<a href='#trade'>Trade Machine</a>" if (news.get("machine") or {}).get("players") else "")
           + (f"<a href='#stories'>Stories</a>" if news.get("articles") else "")
           + ("<a href='#farm'>Farm</a>" if news.get("farm") else "")
           + ("<a href='#history'>History</a>" if (news.get("archive") or {}).get("seasons") else "") + "</div></div>"]
    # Team Sites: every club, American League then National, each to its row in the standings
    leagues = [[], []]
    for d_i, d in enumerate(news["divisions"]):
        for r in d["rows"]:
            leagues[d_i // 3].append(r["team"])
    out.append("<div class=sub><div class=teams><button>Team Sites</button><div class=drop>")
    for i, name in enumerate(("American", "National")):
        out.append(f"<div><small>{name} League</small>")
        for t in sorted(leagues[i], key=db.city):
            out.append(f"<a href='#team-{db.franchises.index(t)}'>{lg(t)}{e(db.city(t))}</a>")
        out.append("</div>")
    out.append("</div></div><a href='#news'>Headlines</a>"
               + f"<a href='#{'recaps' if news['days'] else 'scores'}'>Scores</a>"
               + "<a href='#standings'>Standings</a><a href='#matchups'>Schedule</a>"
               + ("<a href='#stats'>Stats</a>" if news["stats"] else "")
               + ("<a href='#playoffs'>Playoffs</a>" if news.get("playoffs") else "")
               + "<a href='#transactions'>Transactions</a><a href='#injuries'>Injuries</a></div>")
    out.append("<div class=cols><div class=left>")

    # ---- left: scoreboard, your club, hot and cold
    out.append("<div class=mod id=scores><div class=mh>Scoreboard</div><div class=mb>")
    if news["results"]:
        out.append(f"<div class=date style='margin-bottom:4px'>{fmt(news['today'])}</div><div class=scores>")
        for g in news["results"]:
            aw, hw = g["ar"] > g["hr"], g["hr"] > g["ar"]
            fin = "Final" + (f"/{g['innings']}" if g["innings"] > 9 else "")
            out.append(f"<a class=score href='#{gid(g)}' onclick='day0()'><div class=st>{fin}</div>"
                       f"<div class={'w' if aw else ''}><span>{lg(g['away'])}{e(db.short(g['away']))}</span><span>{g['ar']}</span></div>"
                       f"<div class={'w' if hw else ''}><span>{lg(g['home'])}{e(db.short(g['home']))}</span><span>{g['hr']}</span></div></a>")
        out.append("</div>")
    else:
        out.append("No final scores yet.")
    out.append("</div></div>")
    if user in db.franchises and post and news.get("playoffs"):
        mine = [x for x in news["playoffs"] if user in (x["top"], x["other"])]
        lines = []
        for x in mine:
            them = x["other"] if x["top"] == user else x["top"]
            if x["winner"] == user:
                lines.append(f"Won the {x['name']} {x['wins'][user]}-{x['wins'][them]} over the {TM(them)}")
            elif x["winner"]:
                lines.append(f"Lost the {x['name']} {x['wins'][user]}-{x['wins'][them]} to the {TM(them)}")
            else:
                lines.append(f"{x['name']} vs. the {TM(them)}: {e(series_line(x, db.club))}")
        if not mine:
            lines.append("Not in the playoffs this year.")
        out.append(f"<div class=mod><div class=mh>Your club</div><div class=mb>{lg(user)}<span class=big>"
                   f"{TM(user, db.full(user))}</span><br>" + "<br>".join(lines) + "</div></div>")
    if user in db.franchises and not post:
        row, div = next(((r, d) for d in news["divisions"] for r in d["rows"] if r["team"] == user), (None, None))
        if row:
            place = div["rows"].index(row) + 1
            nxt = next((g for g in news["upcoming"] if user in (g["away"], g["home"])), None)
            out.append(f"<div class=mod><div class=mh>Your club</div><div class=mb>{lg(user)}<span class=big>"
                       f"{TM(user, db.full(user))}</span><br>{row['w']}-{row['l']}, "
                       f"{['first', 'second', 'third', 'fourth', 'fifth', 'sixth'][place - 1]} in the {e(div['name'])}"
                       + ("" if row["gb"] == 0 else f", {row['gb']:g} back") + f"<br>Last 10: {row['last10']} &middot; "
                       f"Streak: {row['streak'] or '&ndash;'}<br>Home {row['home']} &middot; Road {row['road']}"
                       + (f"<br>Next: {'at ' + TM(nxt['home']) if nxt['away'] == user else 'vs. ' + TM(nxt['away'])}"
                          if nxt else "") + "</div></div>")
    if news["leaders"]:  # this season's leaders, as the game's Around the League shows them: hitting, then pitching
        year = f"{news['leaders']['year']} " if news["leaders"]["last_season"] or news["leaders"]["final"] else ""
        names_ = news["names"]
        for box, (title, cats) in enumerate(((f"{year}Hitting" if year else "Hitting leaders", ("AVG", "HR", "RBI", "OPS")),
                                            (f"{year}Pitching" if year else "Pitching leaders", ("W", "ERA", "SV", "SO")))):
            out.append(f"<div class=mod id=leaders{box}><div class=mh>{title}</div><div class='tabs lt'>" + "".join(
                f"<button data-g=llg{box} data-i={i} onclick='pickl({box},{i},null)'>{n}</button>"
                for i, n in enumerate(("AL", "NL"))) + "</div><div class='subtabs lt'>" + "".join(
                f"<button data-g=lcat{box} data-i={i} onclick='pickl({box},null,{i})'>{c}</button>"
                for i, c in enumerate(cats)) + "</div><div class=mb>")
            for lgi in (0, 1):
                for ci, c in enumerate(cats):
                    rows_ = news["leaders"].get(lgi, {}).get(c, [])
                    out.append(f"<div class='lpane lp{box}' id=l{box}{lgi}{ci}><table>")
                    for rank, (k, t, v) in enumerate(rows_, 1):
                        short_name = abbrev(names_.get(k) or db.name(k) or "?")
                        cls = " class=mine" if t == user else ""
                        out.append(f"<tr{cls}><td>{rank}. {lg(t)}{PL(k, short_name)}</td><td>{e(v)}</td></tr>")
                    if not rows_:
                        out.append("<tr><td>No one yet</td><td></td></tr>")
                    out.append("</table></div>")
            out.append("<a class=more2 href='#stats'>Full list &rsaquo;</a></div></div>")
    near, reached = news.get("milestones", ([], []))
    if near or reached:  # careers close to a round number, and the ones passed this season
        ab = {"home runs": "HR", "hits": "H", "RBIs": "RBI", "stolen bases": "SB", "wins": "W", "saves": "SV", "strikeouts": "K"}
        out.append("<div class=mod id=msbox><div class=mh>Milestone watch</div><div class=mb><table>")
        for k, t, label, m, gap in near[:8]:
            out.append(f"<tr><td>{lg(t)}{PL(k, abbrev(pn(k)))}<br><span class=date>{gap} {ab[label]} from {m:,}"
                       "</span></td></tr>")
        if reached:
            out.append("<tr><th>Reached this season</th></tr>")
            for k, t, label, m in reached[:5]:
                out.append(f"<tr><td>{lg(t)}{PL(k, abbrev(pn(k)))}<br><span class=date>{m:,} {label}</span></td></tr>")
        out.append("</table></div><a class=more2 href='#milestones'>All milestones &rsaquo;</a></div>")
    wk = news.get("week")
    if wk:  # players of the week (since the previous edition)
        title = "Players of the week" if wk["days"] <= 8 else f"Best since {wk['since'].month}/{wk['since'].day}"
        out.append(f"<div class=mod id=weekbox><div class=mh>{title}</div><div class=mb><table>")
        for lgi in (0, 1):
            for role in ("hitter", "pitcher"):
                if role in wk["leagues"].get(lgi, {}):
                    k, t, line = wk["leagues"][lgi][role]
                    out.append(f"<tr><td>{lg(t)}{PL(k, abbrev(pn(k)))} <span class=date>{('AL', 'NL')[lgi]} "
                               f"{role}</span><br><span class=date>{e(line)}</span></td></tr>")
        out.append("</table></div></div>")
    if news.get("pace"):  # single-season chases
        sl = news.get("season_len", 162)
        out.append("<div class=mod id=pacebox><div class=mh>On pace</div><div class=mb><table>")
        for k, t, label, now_, p162, pseason in news["pace"][:6]:
            extra = f"<br><span class=date>{p162} over 162 games</span>" if sl != 162 else ""  # (its own line: the
            # sidebar is narrow)
            out.append(f"<tr><td>{lg(t)}{PL(k, abbrev(pn(k)))}<br><span class=date>{now_} {e(label)}, on pace for "
                       f"{pseason}</span>{extra}</td></tr>")
        out.append("</table></div></div>")
    if news.get("farm", {}).get("prospects"):  # the farm's best young players
        out.append("<div class=mod id=farmbox><div class=mh>Down on the farm</div><div class=mb><table>")
        for k, t, age, text in news["farm"]["prospects"][:6]:
            out.append(f"<tr><td>{lg(db.org_of.get(t, t))}{PL(k, abbrev(pn(k)))}<br><span class=date>"
                       f"{e(db.tag(t))}: {e(text.split(', ')[0] if ',' in text else text)}</span></td></tr>")
        out.append("</table></div><a class=more2 href='#farm'>Farm report &rsaquo;</a></div>")
    if not post and news["games_played"]:
        rows = [r for d in news["divisions"] for r in d["rows"] if r["streak"]]
        hot = sorted((r for r in rows if r["streak"][0] == "W"), key=lambda r: -int(r["streak"][1:]))[:4]
        cold = sorted((r for r in rows if r["streak"][0] == "L"), key=lambda r: -int(r["streak"][1:]))[:4]
        out.append("<div class=mod><div class=mh>Hot &amp; Cold</div><div class=mb><table>")
        for label, group in (("Winning streaks", hot), ("Losing streaks", cold)):
            out.append(f"<tr><th colspan=2>{label}</th></tr>")
            for r in group:
                out.append(f"<tr><td>{lg(r['team'])}{TM(r['team'])}</td><td>{r['streak']}</td></tr>")
        out.append("</table></div></div>")

    # ---- middle: the top story, standings and matchups, all the headlines, the wire, injuries
    out.append("</div><div class=mid>")
    out.append("<div class=mod><div class=mh>Top story</div><div class='mb lead'>")
    if heads:
        h = heads[0]
        big = next((t for t in h["teams"] if t in db.franchises), None)
        out.append(f"{lg(big, True) if big else ''}<span class=kind>{e(h['kind'])}</span> "
                   f"<span class=date>{short(day(h['day']))}</span><h1>{headline(h)}</h1><p>{story(h)}</p>")
        if len(heads) > 1:
            out.append("<div class=more>")
            for i, h in enumerate(heads[1:5], 1):
                t = next((t for t in h["teams"] if t in db.franchises), None)
                out.append(f"<div>{lg(t) if t else ''}<a href='#{h.get('art') or f's{i}'}'>{e(h['head'])}</a></div>")
            out.append("</div>")
    else:
        out.append("<p>No news yet: play a few days and come back.</p>")
    out.append("</div></div><div class=pair>")
    # standings, tabbed: American / National, then East / Central / West / Wild Card
    mine_dv = next((i for i, d in enumerate(news["divisions"]) for r in d["rows"] if r["team"] == user), 2)
    first = (mine_dv // 3, {0: 2, 1: 1, 2: 0}[mine_dv % 3])  # (league, tab: East, Central, West, Wild Card)
    rc = news.get("race")

    def mark(t):  # y- clinched the division, w- the wild card, e- eliminated (as MLB's standings show them)
        if not rc:
            return ""
        ev = rc["days"].get(t, {})
        m = "y" if "div" in ev else "w" if "wc" in ev else "e" if "out" in ev else ""
        return f"<span class=mk>{m}-</span>" if m else ""
    out.append("<div class=stack><div class=mod id=standings><div class=mh>Standings</div>")
    if post and news.get("playoffs"):
        out.append("<div class=mb><table class=pbrief>")
        for sr in news["playoffs"]:
            out.append(f"<tr><th colspan=2>{sr['name']}</th><td class=date>{e(series_line(sr, db.club))}</td></tr>")
            for t in (sr["top"], sr["other"]):
                won = sr["winner"] == t
                out.append(f"<tr class='{'w' if won else ('out' if sr['winner'] else '')}'><td>{lg(t)}{TM(t)}</td>"
                           f"<td>{sr['wins'][t]}</td><td></td></tr>")
        out.append("</table><a href='#playoffs' style='display:block;margin-top:5px'>The bracket and every game "
                   "&rsaquo;</a></div></div>")
    elif post:
        out.append("<div class=mb>It's the postseason: the season's standings are put away until next year.</div></div>")
    else:
        out.append("<div class=tabs>" + "".join(
            f"<button data-g=lg data-i={i} onclick='pick({i},window._dv)'>{n}</button>"
            for i, n in enumerate(("American", "National"))) + "</div><div class=subtabs>" + "".join(
            f"<button data-g=dv data-i={i} onclick='pick(window._lg,{i})'>{n}</button>"
            for i, n in enumerate(("East", "Central", "West", "Wild Card"))) + "</div><div class=mb>")
        for lgi in (0, 1):
            for tab_i, dv in enumerate((2, 1, 0)):
                d = news["divisions"][3 * lgi + dv]
                out.append(f"<div class=pane id=p{lgi}{tab_i}><table><tr><th>{e(d['name'])}</th><th>W</th><th>L</th>"
                           "<th>Pct</th><th>GB</th><th>L10</th></tr>")
                for r in d["rows"]:
                    gb = "&ndash;" if r["gb"] == 0 else f"{r['gb']:g}"
                    cls = " class=mine" if r["team"] == user else ""
                    out.append(f"<tr{cls} id=t{db.franchises.index(r['team'])}><td>{lg(r['team'])}{mark(r['team'])}"
                               f"<a href='#team-{db.franchises.index(r['team'])}'>{e(db.club(r['team']))}</a></td><td>{r['w']}</td><td>{r['l']}</td>"
                               + f"<td>{r['pct']:.3f}".replace("0.", ".", 1) + f"</td><td>{gb}</td><td>{r['last10']}</td></tr>")
                out.append("</table></div>")
            rows = news["wildcard"].get(lgi, [])
            out.append(f"<div class=pane id=p{lgi}3><table><tr><th>{'AL' if lgi == 0 else 'NL'} Wild Card</th><th>W</th>"
                       "<th>L</th><th>GB</th></tr>")
            for r in rows[:6]:
                gb = "&ndash;" if r["wcgb"] == 0 else f"{r['wcgb']:g}"
                cls = " class=mine" if r["team"] == user else ""
                out.append(f"<tr{cls}><td>{lg(r['team'])}{mark(r['team'])}{TM(r['team'])}</td><td>{r['w']}</td>"
                           f"<td>{r['l']}</td><td>{gb}</td></tr>")
            out.append("</table></div>")
        if rc and any(rc["days"].values()):
            out.append("<p class=date style='margin:4px 0 0'>y- clinched division, w- clinched wild card, "
                       "e- eliminated</p>")
        out.append("<a href='#allstandings' style='display:block;margin-top:5px'>View expanded standings &rsaquo;</a>"
                   + "</div></div>")
    if news.get("power"):  # the top of the power rankings
        out.append("<div class=mod id=powerbox><div class=mh>Power poll</div><div class=mb><table class=pwr>")
        for r in news["power"][:5]:
            out.append(f"<tr><td class=rk>{r['rank']}</td><td>{_move(r)}</td><td>{lg(r['team'])}{TM(r['team'])}</td>"
                       f"<td>{r['w']}-{r['l']}</td></tr>")
        out.append("</table><a href='#power' style='display:block;margin-top:5px'>All 30 clubs &rsaquo;</a></div></div>")
    out.append("</div>")  # (standings and the power poll, one above the other, beside the matchups)
    out.append("<div class=mod id=matchups><div class=mh>" + ("Postseason" if post else "Matchups") + "</div><div class=mb>")
    if news["upcoming"]:
        out.append(f"<div class=date style='margin-bottom:3px'>{fmt(news['next_day'])}</div>")
        for g in news["upcoming"][:7]:
            a, h = g["away"], g["home"]
            sr = next((x for x in news.get("playoffs", []) if g in x["games"]), None)
            if sr:
                n = sr["games"].index(g) + 1
                out.append(f"<div class=date>{sr['name']}, Game {n}: {e(series_line(sr, db.club))}</div>")
            rec = "" if post else " <span class=date>(%s)</span>"
            pr = (news.get("probables") or {}).get(game_key(g)) or {}
            pl_ = news.get("prob_line") or {}
            sp = lambda t: (PL(pr[t], last_of(pr[t])) + (f" <span class=date>({pl_[pr[t]]})</span>"
                                                         if pr[t] in pl_ else "")) if t in pr else "TBD"
            probs = (f"<div class='date probs'>{sp(a)} vs. {sp(h)}</div>" if pr else "")
            out.append(f"<div class=match>{lg(a)}<b>{TM(a)}</b>{rec and rec % news_record(news, a)}<br>"
                       f"<span class=date>at</span> {lg(h)}<b>{TM(h)}</b>{rec and rec % news_record(news, h)}{probs}</div>")
    else:
        out.append("No games on the schedule.")
    out.append("</div></div></div>")
    out.append("<div class=mod id=news><div class=mh>Headlines</div><div class=mb><ul class=heads>")
    for i, h in enumerate(heads):
        out.append(f"<li id=s{i} class='{'mine' if h['mine'] else ''}'><span class=kind>{e(h['kind'])}</span> "
                   f"<span class=date>{short(day(h['day']))}</span><b>{headline(h)}</b><p>{story(h)}</p></li>")
    if not heads:
        out.append("<li>Nothing yet.</li>")
    out.append("</ul>" + (f"<a class=x href='#stories'>All stories ({len(news['articles'])}) &rsaquo;</a>"
                          if news.get("articles") else "") + "</div></div>")
    if rc and rc.get("series") and not post:  # series to watch: the season's last 40%
        out.append("<div class=mod id=watch><div class=mh>Series to watch</div><div class=mb><ul class=list>")
        for r in rc["series"]:
            a, b = r["away"], r["home"]
            d1, d2 = day(r["first"]), day(r["last"])
            when = f"{d1.strftime('%b')} {d1.day}" + (f"&ndash;{d2.day}" if r["last"] != r["first"] and d1.month == d2.month
                                                      else f"&ndash;{d2.strftime('%b')} {d2.day}" if r["last"] != r["first"] else "")
            sa, sb = r["season"][a], r["season"][b]
            ss = ("Their first meetings this season." if not sa + sb else
                  f"Season series tied {sa}-{sb}." if sa == sb else
                  f"{e(db.club(a if sa > sb else b))} lead the season series {max(sa, sb)}-{min(sa, sb)}.")
            out.append(f"<li><b>{lg(a)}{TM(a)} at {lg(b)}{TM(b)}</b> <span class=date>{when}, {r['games']} game"
                       f"{'s' if r['games'] != 1 else ''}</span><br>"
                       f"{e(db.club(a))} {news_record(news, a)}, {e(r['race'][a])}; {e(db.club(b))} {news_record(news, b)}, "
                       f"{e(r['race'][b])}. {ss}" + (" " + hist_ if (hist_ := history_line(news, a, b, lambda t: "the " + e(db.club(t)))) else "")
                       + "</li>")
        out.append("</ul></div></div>")
    if rc and rc["stretch"] and not post:  # the pennant race: the last 20% of the season
        nums, left = rc["numbers"], rc["left"]
        out.append("<div class=mod id=race><div class=mh>Pennant race</div><div class=mb>")
        most_left = max(left.values())
        out.append(f"<p class=date style='margin:0 0 6px'>" + (
            "The regular season is over." if most_left == 0 else
            f"{most_left} game{'s' if most_left != 1 else ''} left. Magic: the leader's wins plus the runner-up's "
            "losses that clinch it. Elim.: the same that end a club's chances.") + "</p>")
        if user is not None:
            ev = rc["days"].get(user, {})
            mine_row = next((r for rows in list(nums["div"].values()) + list(nums["wc"].values())
                             for r in rows if r["team"] == user), None)
            club = e(db.club(user))
            if "div" in ev:
                line = f"the {club} have clinched the {e(DIVISIONS[int(db.teams[user].get(5, 0))])}."
            elif "wc" in ev:
                line = f"the {club} have clinched the wild card."
            elif "out" in ev:
                line = f"the {club} have been eliminated."
            else:
                drow = next(r for r in nums["div"][int(db.teams[user].get(5, 0))] if r["team"] == user)
                lead = nums["div"][int(db.teams[user].get(5, 0))][0]["team"] == user
                wrow = next((r for rows in nums["wc"].values() for r in rows if r["team"] == user), None)
                if lead:
                    line = f"the {club} lead their division, magic number {drow['number']}."
                elif wrow and wrow is next(iter(nums["wc"][int(db.teams[user].get(5, 0)) // 3])):
                    line = f"the {club} lead the wild card, magic number {wrow['number']}."
                else:
                    alive = [(n, what) for n, what in ((drow["number"], "the division"),
                                                       (wrow["number"] if wrow else 0, "the wild card")) if n > 0]
                    n, what = min(alive)  # (the race he's still in: out of the division, alive for the wild card)
                    line = f"the {club} are still alive for {what}, elimination number {n}."
            out.append(f"<p><b>Your club:</b> {line}</p>")

        def race_table(title, rows, won, most):
            h = [f"<tr><th>{e(title)}</th><th>W</th><th>L</th><th style='text-align:left;padding-left:18px'>"
                 f"</th></tr>"]
            alive = [r for i, r in enumerate(rows) if i == 0 or r["number"] > 0][:most]
            for i, r in enumerate(alive):
                t = r["team"]
                if i == 0:
                    what = "Clinched" if t in won else f"Magic {r['number']}"
                else:
                    what = f"Elim. {r['number']}"
                cls = " class=mine" if t == user else ""
                h.append(f"<tr{cls}><td>{lg(t)}{TM(t)}</td><td>{r['w']}</td><td>{r['l']}</td>"
                         f"<td style='text-align:left;padding-left:18px'>{what}</td></tr>")
            return "".join(h)
        for lgi in (0, 1):
            out.append(f"<table style='margin-bottom:8px'>")
            for dv in (3 * lgi + 2, 3 * lgi + 1, 3 * lgi):
                won = {t for t, ev in rc["days"].items() if "div" in ev}
                out.append(race_table(DIVISIONS[dv], nums["div"][dv], won, 4))
            won = {t for t, ev in rc["days"].items() if "wc" in ev}
            out.append(race_table(("AL", "NL")[lgi] + " Wild Card", nums["wc"][lgi], won, 5))
            out.append("</table>")
        out.append("</div></div>")
    dw = news.get("deadline")
    if dw:  # the trade deadline watch: mid-June to a week past July 31
        dd = f"{dw['deadline'].strftime('%B')} {dw['deadline'].day}"
        when = (f"{dw['days']} days to the {dd} trade deadline" if dw["days"] > 1 else
                f"The trade deadline is tomorrow, {dd}" if dw["days"] == 1 else
                "Today is the trade deadline" if dw["days"] == 0 else f"The {dd} deadline has passed: the deals")
        out.append(f"<div class=mod id=deadline><div class=mh>Trade deadline</div><div class=mb>"
                   f"<p class=date style='margin:0 0 6px'>{e(when)}</p>")
        mine_side = next((side for side, rows in (("buyers", dw["buyers"]), ("sellers", dw["sellers"]))
                          if any(r["team"] == user for r in rows)), None)
        my_needs = next((r["needs"] for r in dw["buyers"] if r["team"] == user), [])
        if user is not None and dw["days"] >= 0:
            out.append("<p><b>Your club:</b> " + {
                "buyers": f"the {e(db.club(user))} are in the race: buyers at the deadline" + (
                    ", looking for " + e(" and ".join(ROLE_NAMES[x] for x in my_needs[:2])) + "." if my_needs else "."),
                "sellers": f"the {e(db.club(user))} are out of it: other clubs will call about your veterans.",
                None: f"the {e(db.club(user))} are on the fence: a hot week could make you buyers."}[mine_side] + "</p>")

        def side(title, rows):
            last_col = "Needs" if title == "Buyers" else "Top chip"
            h = [f"<table style='margin-bottom:8px'><tr><th>{title}</th><th>W</th><th>L</th>"
                 f"<th style='text-align:left;padding-left:18px'>Race</th><th style='text-align:left'>{last_col}</th></tr>"]
            for r in rows:
                cls = " class=mine" if r["team"] == user else ""
                if title == "Buyers":
                    what = e(", ".join(ROLE_SHORT.get(x, x) for x in r["needs"]) or "depth")
                else:
                    what = PL(r["chip"]) if r.get("chip") else "&ndash;"
                h.append(f"<tr{cls}><td>{lg(r['team'])}{TM(r['team'])}</td><td>{r['w']}</td><td>{r['l']}</td>"
                         f"<td style='text-align:left;padding-left:18px'>{e(r['spot'])}</td><td style='text-align:left'>{what}</td></tr>")
            if not rows:
                h.append("<tr><td colspan=5>None yet.</td></tr>")
            return "".join(h) + "</table>"
        def block_line(b):
            k, t = b["player"], b["team"]
            pay = (f"${b['pay'] / 1e6:.1f}M" if b["pay"] >= 1_000_000 else f"${b['pay'] // 1000}K") if b["pay"] else ""
            term = b.get("status", "")
            bits = ", ".join(x for x in (f"{b['age']}" if b["age"] else "", pay, term) if x)
            names = [e(db.club(x)) for x in b["fits"]]
            fits = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else ""
            what = ROLE_SHORT.get(b["role"], b["role"]) + (
                f" ({b['hand']})" if b["role"] in ("SP", "RP", "CL") and b["hand"] else "")
            line = f" <span class=date>({e(b['line'])})</span>" if b.get("line") else ""
            return (f"<li>{PL(k)}, {e(what)}, {lg(t)}{TM(t, db.short(t))}{', ' + e(bits) if bits else ''}{line}"
                       + (f": the {fits} are interested." if fits else ".") + "</li>")

        if dw["days"] >= 0:
            out.append(side("Buyers", dw["buyers"]) + side("Sellers", dw["sellers"]))
            out.append("<p style='margin:8px 0 2px'><b>Trading Block</b></p><ul class=list>")
            for b in dw["block"]:
                out.append(block_line(b))
            if not dw["block"]:
                out.append("<li>No club has anyone on its trading block.</li>")
            out.append("</ul>")
            if dw.get("could"):  # League News' own guess, apart from the game's blocks
                out.append("<p style='margin:8px 0 2px'><b>Could be on the move</b></p>"
                           "<p class=date style='margin:0 0 2px'>Not on the block yet, but names to watch as the "
                           "deadline nears.</p><ul class=list>")
                for b in dw["could"]:
                    out.append(block_line(b))
                out.append("</ul>")
        out.append("<p style='margin:8px 0 2px'><b>Deadline deals</b></p><ul class=list>")
        for s_ in dw["deals"][:12]:
            out.append(f"<li><span class=date>{short(day(s_['day']))}:</span> {story(s_)}</li>")
        if not dw["deals"]:
            out.append("<li>No deals yet.</li>")
        out.append("</ul></div></div>")
    off = news.get("offseason")
    if post and off:  # the offseason preview, from the postseason on
        out.append("<div class=mod id=offseason><div class=mh>Offseason preview</div><div class=mb>")
        if user is not None:
            mine = [r for r in off["free_agents"] if r["team"] == user]
            amt, n = off["committed"].get(user, (0, 0))
            out.append(f"<p><b>Your club:</b> the {e(db.club(user))} have {len(mine) or 'no'} free agent"
                       f"{'s' if len(mine) != 1 else ''} to be and {e(money(amt) or '$0')} committed to {n} player"
                       f"{'s' if n != 1 else ''} for next season.</p>")
        out.append("<p style='margin:8px 0 2px'><b>Top free agents</b></p><ul class=list>")
        for r in off["free_agents"][:12]:
            out.append(f"<li>{offseason_line(r, db, PL, TM, lg)}</li>")
        if not off["free_agents"]:
            out.append("<li>No big-leaguer's contract runs out this winter.</li>")
        out.append("</ul>")
        if off["retire"]:
            out.append("<p style='margin:8px 0 2px'><b>Retirement watch</b></p><p class=date style='margin:0 0 2px'>"
                       "Veterans who could call it a career.</p><ul class=list>")
            for r in off["retire"][:6]:
                out.append(f"<li>{offseason_line(r, db, PL, TM, lg)}</li>")
            out.append("</ul>")
        top = sorted(off["committed"].items(), key=lambda kv: -kv[1][0])[:5]
        out.append("<p style='margin:8px 0 2px'><b>Committed for next season</b></p><table>"
                   "<tr><th>Club</th><th>Payroll</th><th>Players</th></tr>")
        for t, (amt, n) in top:
            cls = " class=mine" if t == user else ""
            out.append(f"<tr{cls}><td>{lg(t)}{TM(t)}</td><td>{e(money(amt))}</td><td>{n}</td></tr>")
        out.append("</table></div></div>")
    if news["days"]:  # every game of the last week, written up; the day's best first, as the Game of the Day
        out.append("<div class=mod id=recaps><div class=mh>Scores &amp; recaps</div><div class=subtabs>")
        for i, (d, _) in reversed(list(enumerate(news["days"]))):  # oldest on the left, the newest (picked) right
            out.append(f"<button data-g=day data-i={i} onclick='pickday({i})'>{day(d).strftime('%a')} "
                       f"{day(d).month}/{day(d).day}</button>")
        out.append("</div><div class=mb>")
        for i, (d, rs) in enumerate(news["days"]):
            out.append(f"<div class=dpane id=d{i}><div class=date style='margin-bottom:4px'>{fmt(day(d))}</div>")
            for r in rs:
                g = r["game"]
                kick = "<span class=kick>Game of the day</span>" if r["gotd"] else ""
                more = f" <a class=fs href='#{r['art']}'>Game story &rsaquo;</a>" if r.get("art") else ""
                bx = news["box"].get(game_key(g))
                if bx:
                    st_ = stars(bx)
                    more += (f"<br><span class=date>Stars: {st_}</span>" if st_ else "") + \
                        f" <a class=fs href='#box-{gid(g)}'>Box score &rsaquo;</a>"
                head_ = f"<a href='#{r['art']}'>{e(r['head'])}</a>" if r.get("art") else e(r["head"])
                out.append(f"<div class='recap{' gotd' if r['gotd'] else ''}{' mine' if r['mine'] and not r['gotd'] else ''}'"
                           f" id={gid(g)}>{line_table(g)}"
                           f"<div>{kick}<b>{head_}</b><p>{linkify(r['body'], (), (r['win'], r['lose']))}{more}</p></div></div>")
            out.append("</div>")
        out.append("</div></div>")
    out.append(awards_box(news, lg, PL, TM, most=5))
    out.append(all_star_box(news, lg, PL, TM))
    out.append("<div class=mod id=wire><div class=mh>Transactions</div><div class=mb><ul class=list>")
    for s in sorted(news["trades"] + news["moves"], key=lambda s: -s["day"])[:15]:  # newest first (the page: all)
        out.append(f"<li><span class=date>{short(day(s['day']))}:</span> {story(s)}</li>")
    if not news["trades"] and not news["moves"]:
        out.append("<li>None yet.</li>")
    out.append("</ul></div><a class=more2 href='#transactions'>All transactions &rsaquo;</a></div>"
               "<div class=mod id=injuries><div class=mh>Injury report</div><div class=mb><ul class=list>")
    majors = [s for s in news["injuries"] if s["big_club"]]
    minors = [s for s in news["injuries"] if not s["big_club"]]
    for s in majors:
        out.append(f"<li>{story(s)}</li>")
    if not majors:
        out.append("<li>Every big-league club is healthy.</li>")
    out.append("</ul>")
    if minors:  # (folded away: most readers only care about the big clubs)
        out.append(f"<details class=minors><summary>In the minors: {len(minors)} "
                   f"injur{'y' if len(minors) == 1 else 'ies'} <span class=s>Show &#9656;</span><span class=h>Hide &#9662;</span>"
                   "</summary><ul class=list>")
        for s in minors:
            out.append(f"<li>{story(s)}</li>")
        out.append("</ul></details>")
    out.append("</div></div>")
    if not post:  # every division at once, as the old "expanded standings" page had it
        out.append("<div class=mod id=allstandings><div class=mh>Expanded standings</div><div class=mb>")
        for d in news["divisions"]:
            has_odds = any("odds" in r for r in d["rows"])
            def pctf(v, done=False, out=False):  # (100 only once clinched, 0 only once out)
                if v >= 99.5 and not done:
                    return "&gt;99"
                if v < 0.5 and not out:
                    return "&lt;1"
                return f"{v:.0f}"
            out.append(f"<table style='margin-bottom:8px'><tr><th>{e(d['name'])}</th><th>W</th><th>L</th><th>Pct</th>"
                       "<th>GB</th><th>Home</th><th>Road</th><th>RS</th><th>RA</th><th>Strk</th>" +
                       ("<th title='Chance to win the division'>Div %</th><th title='Chance to make the postseason'>"
                        "Post %</th><th title='Magic number (leader) or elimination number'>M/E</th>" if has_odds
                        else "") + "</tr>")
            for r in d["rows"]:
                gb = "&ndash;" if r["gb"] == 0 else f"{r['gb']:g}"
                cls = " class=mine" if r["team"] == user else ""
                me_ = r.get("magic") if r.get("magic") is not None else r.get("elim")
                out.append(f"<tr{cls}><td>{lg(r['team'])}{TM(r['team'])}</td><td>{r['w']}</td><td>{r['l']}</td>"
                           + f"<td>{r['pct']:.3f}".replace("0.", ".", 1) + f"</td><td>{gb}</td><td>{r['home']}</td>"
                           f"<td>{r['road']}</td><td>{r['rs']}</td><td>{r['ra']}</td><td>{r['streak']}</td>" +
                           ((f"<td>{pctf(r['odds'][0], r.get('magic') == 0, r.get('elim') == 0)}</td>"
                             f"<td>{pctf(r['odds'][1], r.get('magic') == 0, False)}</td>" if "odds" in r else
                             "<td></td><td></td>") + "<td>" + ("&ndash;" if me_ is None else ("C" if r.get("magic") == 0
                                                                                          else "E" if me_ == 0 else str(me_))) + "</td>"
                            if has_odds else "") + "</tr>")
            out.append("</table>")
        if any("odds" in r for d in news["divisions"] for r in d["rows"]):
            out.append("<p class=date>Div % and Post %: each club's chances, from playing the rest of the schedule "
                       "out hundreds of times, each club as good as its runs scored and allowed say. M/E: the magic number for a "
                       "division leader (its wins plus the nearest rival's losses that clinch it), the elimination "
                       "number for the rest; C once clinched, E once eliminated.</p>")
        out.append("</div></div>")

    # ---- right: the navy rail
    out.append("</div><div class=rail><div class=mod><div class=mh>News<span class=r>Your league</span></div><ul>")
    for i, h in enumerate(heads[:10]):
        # (to the story's own page when it has one, else his player page, else its place in the headlines)
        out.append(f"<li class='{'mine' if h['mine'] else ''}'>" +
                   (rail_link(h) if h.get("art") or h.get("players") else f"<a href='#s{i}'>{e(h['head'])}</a>") +
                   "</li>")
    if not heads:
        out.append("<li>Nothing yet.</li>")
    out.append("</ul><a class=x href='#news'>More news &rsaquo;</a></div>")
    wire = sorted(news["trades"] + news["moves"], key=lambda s: -s["day"])[:6]
    if wire:
        out.append("<div class=mod><div class=mh>Transactions</div><ul>")
        for s in wire:
            out.append(f"<li><span class=date>{short(day(s['day']))}:</span> {rail_link(s)}</li>")
        out.append("</ul><a class=x href='#wire'>All transactions &rsaquo;</a></div>")
    hurt = [s for s in news["injuries"] if s["big_club"]][:6]
    if hurt:
        out.append("<div class=mod><div class=mh>Injuries</div><ul>")
        for s in hurt:
            out.append(f"<li>{rail_link(s)}</li>")
        out.append("</ul><a class=x href='#injuries'>Injury report &rsaquo;</a></div>")
    out.append("</div></div>")
    out.append(team_pages(news, lg, gid, PL, TM, story))
    for d_, rs_ in news["days"]:  # a page for every box score of the week's games
        for r in rs_:
            g = r["game"]
            bx = news["box"].get(game_key(g))
            if not bx:
                continue
            out.append(f"<div class=teampage id=box-{gid(g)}><a class=back href='#top'>&lsaquo; Back to the front page"
                       f"</a><div class=mod><div class=mh>{e(db.club(g['away']))} {g['ar']}, {e(db.club(g['home']))} "
                       f"{g['hr']}{' (' + str(g['innings']) + ')' if g['innings'] > 9 else ''}</div><div class=mb>"
                       f"<p class=date>{fmt(day(g['day']))}</p>{line_table(g)}<p><b>{e(r['head'])}</b></p>"
                       f"<p>{linkify(r['body'], (), (r['win'], r['lose']))}"
                       + (f" <a class=fs href='#{r['art']}'>Game story &rsaquo;</a>" if r.get("art") else "")
                       + f"</p>{box_tables(bx)}</div></div></div>")
    out.append(article_pages(news, lg, linkify, line_table, need))
    out.append(stats_page(news, lg, PL, TM))
    out.append(transactions_page(news, lg, story))
    out.append(milestones_page(news, lg, PL, TM))
    out.append(alltime_page(news, lg, PL, TM))
    out.append(history_page(news, lg, PL, TM))
    out.append(awards_page(news, lg, PL, TM))
    out.append(playoffs_page(news, lg, TM, gid, PL))
    out.append(farm_page(news, lg, PL))
    out.append(power_page(news, lg, PL, TM))
    out.append(schedule_pages(news, lg, gid))
    out.append(trade_page(news))
    out.append("<div id=playerpage class=teampage></div>")
    season = (news["today"] or day(min((g["day"] for g in news["games"]), default=21000))).year
    need.update(news["history"])  # (every player with season lines: a past season's club page lists them)
    # (the player pages' data as JSON the browser doesn't run: parsed the first time a player page or a past
    # season's club page needs it, not each time the page opens)
    out.append(f"<script type=application/json id=pdj>{player_data(news, need)}</script>"
               "<script>Object.defineProperty(window,'PD',{configurable:true,get:function(){var v=JSON.parse("
               "document.getElementById('pdj').textContent);Object.defineProperty(window,'PD',{value:v});return v;}});"
               f"var TT={team_table(db)},NOW={season},FACES={json.dumps(news.get('faces_url'))};</script>")
    out.append("<div class=foot><div class=links><a href='#news'>Headlines</a><a href='#scores'>Scores</a>"
               f"<a href='#{'standings' if post else 'allstandings'}'>Standings</a><a href='#transactions'>Transactions</a>"
               "<a href='#injuries'>Injuries</a></div>"
               "<div class=fine>Made by the MVP05-Plus Launcher from your save. Names, teams and logos are read from your "
               "own copy of the game. Nothing in your save is changed.</div></div></div>")
    out.append("<script src='editions.js'></script><script>(function(){var E=window.EDITIONS;if(!E||E.length<2)return;"
               "var me=decodeURIComponent(location.pathname.split('/').pop()),i=-1;E.forEach(function(x,n){if(x[0]==me)i=n;});"
               "var h='';if(i>=0&&i+1<E.length)h+=\"<a href='\"+E[i+1][0]+\"'>&lsaquo; Previous issue</a>\";"
               "h+=\"<select aria-label='Back issues' onchange='if(this.value)location.href=this.value'>"
               "<option value=''>Back issues (\"+E.length+\")</option>\";E.forEach(function(x){h+=\"<option value='\"+x[0]+\"'\""
               "+(x[0]==me?' disabled':'')+'>'+x[1]+(x[0]==me?' (this one)':'')+'</option>';});h+='</select>';"
               "if(i>0)h+=\"<a href='\"+E[i-1][0]+\"'>Next issue &rsaquo;</a>\";if(i>0)h+=\"<a href='\"+E[0][0]+\"'><b>Latest</b></a>\";"
               "document.getElementById('issues').innerHTML=h;})();</script>")
    out.append(f"<script>{SCRIPT}{TRADE_SCRIPT}function show(t){{var r=document.getElementById('t'+t);if(!r)return;"
               f"var p=r.closest('.pane');if(p)pick(+p.id[1],+p.id[2]);}}pick({first[0]},{first[1]});"
               "function route(){var h=location.hash.slice(1),t=h.indexOf('team-')==0||h.indexOf('sched-')==0||h.indexOf('preview-')==0||h.indexOf('art-')==0||h.indexOf('box-')==0?document.getElementById(h):null;"
               "if(h.indexOf('p-')==0)t=showPlayer(h.slice(2));if(h.indexOf('trade')==0&&document.getElementById('tmj')){t=document.getElementById('trade');tmOpen(h.slice(6));}if(h.indexOf('ty-')==0)t=showTeamYear(h.slice(3));if(['stats','transactions','milestones','alltime','awards','farm','power','playoffs','stories','history'].indexOf(h)>=0)t=document.getElementById(h);"
               "document.querySelectorAll('.teampage').forEach(function(p){p.style.display=p==t?'block':'none'});"
               "document.querySelector('.cols').style.display=t?'none':'flex';if(t){window.scrollTo(0,0);return;}"
               "var el=h&&document.getElementById(h);if(el){var d=el.closest('.dpane');if(d)pickday(+d.id.slice(1));"
               "var q=el.closest('.pane');if(q)pick(+q.id[1],+q.id[2]);el.scrollIntoView();}}"
               "window.addEventListener('hashchange',route);"
               "function pickday(i){tab('day',i);document.querySelectorAll('.dpane').forEach(function(p){"
               "p.classList.toggle('on',p.id=='d'+i)});}function day0(){pickday(0);}pickday(0);"
               "var LS=[[0,0],[0,0]];function pickl(b,l,c){if(l!==null)LS[b][0]=l;if(c!==null)LS[b][1]=c;"
               "l=LS[b][0];c=LS[b][1];tab('llg'+b,l);tab('lcat'+b,c);document.querySelectorAll('.lp'+b)"
               ".forEach(function(p){p.classList.toggle('on',p.id=='l'+b+l+c)});}"
               f"pickl(0,{first[0]},0);pickl(1,{first[0]},0);pickstats({first[0]},0);pickaw('awf',{first[0]},0);"
               f"pickaw('awp',{first[0]},0);pickaw('asv',{first[0]},0);"
               "document.querySelectorAll('table.stats th[data-def]').forEach(function(th){sortT(th);});route();</script>")
    out.append("</body></html>")
    logos = "".join(f".{c}{{background-image:url({u})}}" for v in used.values() if v for c, u in [v])
    return ap_possessives("".join(out).replace("</style>", logos + "</style>", 1))


def _or_dash(v, dash="&ndash;"):
    return dash if v is None else v


def team_pages(news, lg, gid, PL, TM, story):
    """One page a club (shown in place of the front page by #team-<n>): record and place, the season so far by
    game, the roster with each player's line, injuries, transactions and headlines about the club."""
    db, e = news["db"], html.escape
    stats = news["stats"] or {}
    bat, pit = stats.get("bat", {}), stats.get("pit", {})
    names = news["names"]
    recapped = {gid(r["game"]) for _, rs in news["days"] for r in rs}
    out = []
    rows = {r["team"]: (r, d) for d in news["divisions"] for r in d["rows"]}
    short_day = lambda n: f"{day(n).month}/{day(n).day}"
    for i, t in enumerate(db.franchises):
        out.append(f"<div class=teampage id=team-{i}><a class=back href='#top'>&lsaquo; Back to the front page</a>"
                   f"<div class=mod><div class=mh>{e(db.full(t))}</div><div class='mb thead'>{lg(t, True)}<div>"
                   f"<h1>{e(db.full(t))}</h1>")
        row, div = rows.get(t, (None, None))
        if row and not news["postseason"]:
            place = div["rows"].index(row) + 1
            out.append(f"<p class=big>{row['w']}-{row['l']}, {_ord(place)} in the {e(div['name'])}"
                       + ("" if row["gb"] == 0 else f", {_back(row['gb'])}") + "</p>"
                       f"<p>Last 10: {row['last10']} &middot; Streak: {row['streak'] or '&ndash;'} &middot; "
                       f"Home {row['home']} &middot; Road {row['road']}</p><p>Runs: {row['rs']} scored, {row['ra']} allowed "
                       f"({row['rs'] - row['ra']:+d})</p>".replace("(-", "(&minus;"))
            if row.get("odds"):
                dv_, po_ = row["odds"]
                fmt_ = lambda v: ("&gt;99%" if v >= 99.5 and row.get("magic") != 0 else
                                  "&lt;1%" if v < 0.5 and row.get("elim") != 0 else f"{v:.0f}%")
                me_ = ("clinched" if row.get("magic") == 0 else f"magic number {row['magic']}" if row.get("magic")
                       else "eliminated" if row.get("elim") == 0 else f"elimination number {row['elim']}"
                       if row.get("elim") is not None else "")
                out.append(f"<p>Chances: {fmt_(dv_)} to win the division, {fmt_(po_)} to make the postseason"
                           + (f" &middot; {me_}" if me_ else "") + "</p>")
            pw = next((r for r in news.get("power", []) if r["team"] == t), None)
            if pw:
                out.append(f"<p>Power ranking: <a href='#power'>No. {pw['rank']}</a> {_move(pw)}</p>")
        out.append("</div></div></div>")
        # its division's standings, and its league's wild card race (the regular season)
        div = next((d for d in news["divisions"] if any(r["team"] == t for r in d["rows"])), None)
        if div and not news["postseason"] and news["games_played"]:
            lgi = DIVISIONS.index(div["name"]) // 3
            out.append(f"<div class=pair><div class=mod><div class=mh>{e(div['name'])}</div><div class=mb><table class='res st'>"
                       "<tr><th></th><th>W</th><th>L</th><th>Pct</th><th>GB</th><th>L10</th><th>Strk</th></tr>")
            for r in div["rows"]:
                out.append(f"<tr{' class=me' if r['team'] == t else ''}><td>{lg(r['team'])}{TM(r['team'])}</td>"
                           f"<td>{r['w']}</td><td>{r['l']}</td><td>{r['pct']:.3f}".replace("0.", ".", 1)
                           + f"</td><td>{'&ndash;' if r['gb'] == 0 else f'{r[chr(103) + chr(98)]:g}'}</td>"
                           f"<td>{r['last10']}</td><td>{r['streak'] or '&ndash;'}</td></tr>")
            out.append("</table></div></div>")
            wc = news.get("wildcard", {}).get(lgi, [])
            leaders = [d["rows"][0] for d in news["divisions"][3 * lgi:3 * lgi + 3]]
            out.append(f"<div class=mod><div class=mh>{'AL' if lgi == 0 else 'NL'} Wild Card</div><div class=mb>"
                       "<table class='res st'><tr><th></th><th>W</th><th>L</th><th>GB</th></tr>")
            show = wc[:5] if not any(r["team"] == t for r in wc[5:]) else wc[:4] + [r for r in wc if r["team"] == t]
            for r in show:
                gb = r.get("wcgb", 0)
                out.append(f"<tr{' class=me' if r['team'] == t else ''}><td>{lg(r['team'])}{TM(r['team'])}</td>"
                           f"<td>{r['w']}</td><td>{r['l']}</td><td>{'&ndash;' if gb == 0 else f'{gb:g}'}</td></tr>")
            out.append("<tr><th colspan=4>Division leaders</th></tr>")
            for r in leaders:
                out.append(f"<tr{' class=me' if r['team'] == t else ''}><td>{lg(r['team'])}{TM(r['team'])}</td>"
                           f"<td>{r['w']}</td><td>{r['l']}</td><td></td></tr>")
            out.append("</table><a href='#allstandings'>All the standings &rsaquo;</a></div></div></div>")
        yrs = []  # (its seasons in League News' archive: record, finish, postseason)
        for y, v in sorted(((news.get("archive") or {}).get("seasons") or {}).items(), reverse=True):
            st = (v.get("standings") or {}).get(str(t))
            if not st:
                continue
            mates = sorted((r for r in v["standings"].values() if r[2] == st[2]), key=lambda r: (-r[0], r[1]))
            place = mates.index(st) + 1 if st in mates else None
            res = ""
            for x in sorted(v.get("postseason") or [], key=lambda x: -x["round"]):
                if t in (x["top"], x["other"]):
                    res = ("Won the World Series" if x["name"] == "World Series" and x.get("winner") == t else
                           f"Lost the {x['name']}" if x.get("winner") and x["winner"] != t else
                           f"Won the {x['name']}" if x.get("winner") == t else f"In the {x['name']}")
                    break
            yrs.append(f"<tr><td>{y}</td><td>{st[0]}-{st[1]}</td><td>{_ord(place) + ' in the ' + DIVISIONS[st[2]] if place and 0 <= st[2] < 6 else ''}</td>"
                       f"<td>{res}</td></tr>")
        if len(yrs) > 1 or (yrs and news["postseason"]):
            out.append("<div class=mod><div class=mh>Through the years</div><div class=mb><table class=years>"
                       "<tr><th>Year</th><th>Record</th><th>Finish</th><th>Postseason</th></tr>" + "".join(yrs) +
                       "</table><a href='#history'>Dynasty history &rsaquo;</a></div></div>")
        cm = (news.get("club_moves") or {}).get(i)
        if cm:  # (the archived trades that helped and hurt it most: articles05.club_moves)
            good_, bad_ = [m for m in cm if m["good"]], [m for m in cm if not m["good"]]
            out.append("<div class=mod><div class=mh>Defining trades</div><div class=mb>"
                       + ("<p style='margin:0 0 2px'><b>The best</b></p><ul class=list>" + "".join(
                           f"<li><span class=date>{e(m['date'])}</span> {e(m['text'])}</li>" for m in good_) + "</ul>"
                          if good_ else "")
                       + ("<p style='margin:8px 0 2px'><b>The ones that got away</b></p><ul class=list>" + "".join(
                           f"<li><span class=date>{e(m['date'])}</span> {e(m['text'])}</li>" for m in bad_) + "</ul>"
                          if bad_ else "") + "</div></div>")
        out.append("<div class=pair>")
        mine = [g for g in news["games"] if t in (g["away"], g["home"])]
        played = sorted((g for g in mine if g["played"]), key=lambda g: g["day"])[-10:][::-1]
        coming = sorted((g for g in mine if not g["played"]), key=lambda g: g["day"])[:8]
        out.append("<div class=mod><div class=mh>Last 10 games</div><div class=mb><table class=res>")
        for g in played:
            home = g["home"] == t
            opp = g["away"] if home else g["home"]
            us, them = (g["hr"], g["ar"]) if home else (g["ar"], g["hr"])
            score = f"{us}-{them}" + (f" ({g['innings']})" if g["innings"] > 9 else "")
            link = (f"<a href='#box-{gid(g)}'>{score}</a>" if game_key(g) in (news.get("box") or {}) and gid(g) in recapped
                    else f"<a href='#{gid(g)}'>{score}</a>" if gid(g) in recapped else score)
            out.append(f"<tr><td>{short_day(g['day'])}</td><td>{'vs.' if home else 'at'} {lg(opp)}"
                       f"<a href='#team-{db.franchises.index(opp)}'>{e(db.club(opp))}</a></td>"
                       f"<td class={'w' if us > them else 'l'}>{'W' if us > them else 'L'}</td><td>{link}</td></tr>")
        if not played:
            out.append("<tr><td>No games yet.</td></tr>")
        out.append("</table>" + (f"<a href='#sched-{i}'>Full schedule and season series &rsaquo;</a>" if mine else "")
                   + (f"<br><a href='#trade-{i}'>Trade Machine &rsaquo;</a>"
                      if (news.get("machine") or {}).get("players") else "")
                   + "</div></div>"
                   "<div class=mod><div class=mh>Coming up</div><div class=mb><table class=res>")
        for g in coming:
            home = g["home"] == t
            opp = g["away"] if home else g["home"]
            pr_ = (news.get("probables") or {}).get(game_key(g)) or {}
            sp_ = (" <span class=date>" + " vs. ".join(
                (names.get(pr_[x]) or db.name(pr_[x]) or "?").split(" ", 1)[-1] if x in pr_ else "TBD"
                for x in (t, opp)) + "</span>") if pr_ else ""
            out.append(f"<tr><td>{day(g['day']).strftime('%a')} {short_day(g['day'])}</td><td>{'vs.' if home else 'at'} "
                       f"{lg(opp)}<a href='#team-{db.franchises.index(opp)}'>{e(db.club(opp))}</a>{sp_}</td>"
                       f"<td>{news_record(news, opp)}</td></tr>")
        if not coming:
            out.append("<tr><td>Nothing on the schedule.</td></tr>")
        out.append("</table></div></div></div>")
        # the roster: hitters, then pitchers, with this season's lines
        lnorm = news["norms"].get((stats.get("year"), int(db.teams.get(t, {}).get(4, -1))))
        keys = news["rosters"].get(i, [])
        nm = lambda k: names.get(k) or db.name(k) or "?"
        hitters = [k for k in keys if k in bat or (k not in pit and db.pos(k) not in ("RHP", "LHP"))]
        pitchers = [k for k in keys if k not in hitters]
        order = {"C": 0, "1B": 1, "2B": 2, "3B": 3, "SS": 4, "OF": 5, "DH": 6}
        hitters.sort(key=lambda k: (order.get(db.pos(k), 7), -bat.get(k, {}).get("ab", 0)))
        pitchers.sort(key=lambda k: (-pit.get(k, {}).get("outs", 0)))
        label = f"{stats.get('year', '')} " if stats.get("last_season") or stats.get("final") else ""
        out.append(f"<div class=mod><div class=mh>{label}Roster</div><div class=mb><table class=roster><tr><th>Pos</th>"
                   "<th>Hitter</th><th>AB</th><th>AVG</th><th>HR</th><th>RBI</th><th>R</th><th>SB</th><th>OPS</th><th>OPS+</th></tr>")
        for k in hitters:
            b = bat.get(k)
            line = (f"<td>{b['ab']}</td><td>{(b['h'] / b['ab']):.3f}</td>".replace(">0.", ">.") if b and b["ab"] else
                    "<td>0</td><td>&ndash;</td>") + (f"<td>{b['hr']}</td><td>{b['rbi']}</td><td>{b['r']}</td>"
                                                    f"<td>{b['sb']}</td><td>{rate3(obp(b) + slg(b)) if b['ab'] else '&ndash;'}</td>"
                                                    f"<td>{_or_dash(ops_plus(b, lnorm))}</td>" if b else "<td></td>" * 6)
            out.append(f"<tr><td>{db.pos(k)}</td><td>{PL(k)}</td>{line}</tr>")
        out.append("</table><table class=roster><tr><th></th><th>Pitcher</th><th>G</th><th>W-L</th><th>ERA</th>"
                   "<th>SV</th><th>IP</th><th>SO</th><th>ERA+</th></tr>")
        for k in pitchers:
            p = pit.get(k)
            if p and p["g"]:
                era = f"{27 * p['er'] / p['outs']:.2f}" if p["outs"] else "&ndash;"
                line = (f"<td>{p['g']}</td><td>{p['w']}-{p['l']}</td><td>{era}</td><td>{p['sv']}</td>"
                        f"<td>{p['outs'] // 3}.{p['outs'] % 3}</td><td>{p['so']}</td>"
                        f"<td>{_or_dash(era_plus(p, lnorm), '&infin;' if not p['er'] and p['outs'] else '&ndash;')}</td>")
            else:
                line = "<td>0</td>" + "<td></td>" * 6
            out.append(f"<tr><td>{db.pos(k)}</td><td>{PL(k)}</td>{line}</tr>")
        out.append("</table></div></div>")
        # looking ahead, once the club's season is over: eliminated, out of the playoffs, or beaten in a series
        rc, off = news.get("race"), news.get("offseason")
        done = (rc and "out" in rc["days"].get(t, {})) or (news["postseason"] and (
            t not in news.get("playoff_clubs", ()) or any(
                sr["winner"] and sr["winner"] != t and t in (sr["top"], sr["other"]) for sr in news.get("playoffs", []))))
        if off and done:
            mine = [r for r in off["free_agents"] if r["team"] == t]
            old = [r for r in off["retire"] if r["team"] == t]
            amt, n = off["committed"].get(t, (0, 0))
            out.append(f"<div class=mod><div class=mh>Looking ahead</div><div class=mb>"
                       f"<p>{e(money(amt) or '$0')} committed to {n} player{'s' if n != 1 else ''} for next season.</p>"
                       "<p style='margin:8px 0 2px'><b>Free agents to be</b></p><ul class=list>")
            for r in mine:
                out.append(f"<li>{offseason_line(r, db, PL, TM, lg, with_team=False)}</li>")
            if not mine:
                out.append("<li>None: every contract runs past this season, or belongs to a player the club still "
                           "controls.</li>")
            out.append("</ul>")
            if old:
                out.append("<p style='margin:8px 0 2px'><b>Retirement watch</b></p><ul class=list>")
                for r in old:
                    out.append(f"<li>{offseason_line(r, db, PL, TM, lg, with_team=False)}</li>")
                out.append("</ul>")
            out.append("</div></div>")
        out.append(farm_box(news, t, PL))
        # news about the club
        about = lambda s_: t in s_["teams"] or t in s_.get("raw_teams", [])
        heads = [s_ for s_ in news["stories"] if about(s_) and s_["kind"] not in ("Injury", "Suspension")][:8]
        hurt = [s_ for s_ in news["injuries"] if about(s_)]
        wire = sorted((s_ for s_ in news["trades"] + news["moves"] if about(s_)), key=lambda s_: -s_["day"])[:12]
        out.append("<div class=pair><div class=mod><div class=mh>News</div><div class=mb><ul class=heads>")
        for h in heads:
            out.append(f"<li><span class=kind>{e(h['kind'])}</span> <span class=date>{short_day(h['day'])}</span>"
                       f"<b>{(chr(60) + 'a href=' + chr(39) + '#' + h['art'] + chr(39) + chr(62) + e(h['head']) + '</a>') if h.get('art') else e(h['head'])}</b><p>{story(h)}</p></li>")
        if not heads:
            out.append("<li>No news yet.</li>")
        out.append("</ul></div></div><div class=mod><div class=mh>Injuries</div><div class=mb><ul class=list>")
        for h in hurt:
            out.append(f"<li>{story(h)}</li>")
        if not hurt:
            out.append("<li>Nobody's hurt.</li>")
        out.append("</ul></div><div class=mh>Transactions</div><div class=mb><ul class=list>")
        for h in wire:
            out.append(f"<li><span class=date>{short_day(h['day'])}:</span> {story(h)}</li>")
        if not wire:
            out.append("<li>None yet.</li>")
        out.append("</ul></div></div></div>")
        arts = [a for a in news.get("articles", []) if t in a["teams"]][:12]
        if arts:
            out.append("<div class=mod><div class=mh>Stories</div><div class=mb><ul class=list>")
            for a in arts:
                out.append(f"<li><span class=kind>{e(a['kind'])}</span> <span class=date>{short_day(a['day'])}</span> "
                           f"<a href='#{a['id']}'>{e(a['head'])}</a></li>")
            out.append("</ul></div></div>")
        out.append("</div>")
    return "".join(out)


def article_pages(news, lg, linkify, line_table, need=None):
    """#art-<n>: each article (articles05) on its page; #stories: every article, newest first, by kind"""
    db, e = news["db"], html.escape
    arts = news.get("articles") or []
    need = need if need is not None else set()
    if not arts:
        return ""
    short = lambda d: f"{AP_MONTHS[d.month - 1]} {d.day}, {d.year}"
    out = []
    for a in arts:
        L = lambda text: linkify(text, a["players"], list(db.franchises))  # (every club's full name links to its page)
        big = next((t for t in a["teams"] if t in db.franchises), None)
        out.append(f"<div class=teampage id={a['id']}><a class=back href='#top'>&lsaquo; Back to the front page</a>"
                   f"<div class=mod><div class='mb art'><div class=arthead>{lg(big, True) if big else ''}<div>"
                   f"<span class=kind>{e(a['kind'])}</span> <span class=date>{short(day(a['day']))}</span>"
                   f"<h1>{e(a['head'])}</h1>" + (f"<p class=dek>{e(a['dek'])}</p>" if a["dek"] else "") +
                   "</div></div>")
        for b in a["blocks"]:
            k = b[0]
            if k == "p":
                out.append(f"<p>{L(b[1])}</p>")
            elif k == "h":
                out.append(f"<h2>{L(b[1])}</h2>")
            elif k == "h3":
                out.append(f"<h3>{L(b[1])}</h3>")
            elif k == "ul":  # (an item may be (text, article id): a link to its story)
                more = lambda a_: f" <a class=fs href='#{a_}'>Full story &rsaquo;</a>" if a_ else ""
                out.append("<ul class=list>" + "".join(
                    f"<li>{L(x[0])}{more(x[1])}</li>" if isinstance(x, tuple) else f"<li>{L(x)}</li>"
                    for x in b[1]) + "</ul>")
            elif k == "ol":  # (title, text) or (title, text, article id)
                more = lambda a_: f" <a class=fs href='#{a_}'>Full story &rsaquo;</a>" if a_ else ""
                def badges(gs):  # (each club's grade, colored by the letter)
                    return "<div class=grades>" + "".join(
                        f"<span class='gr g{e(g[0])}'><b>{e(g)}</b> {e(c)}</span>" for c, g in gs) + "</div>" if gs else ""
                out.append("<div class=items>" + "".join(
                    f"<h3>{L(it[0])}</h3>{badges(it[3] if len(it) > 3 else None)}"
                    f"<p>{L(it[1])}{more(it[2] if len(it) > 2 else None)}</p>" for it in b[1]) +
                    "</div>")
            elif k == "line":
                out.append(line_table(b[1]))
            elif k == "note":
                out.append(f"<p class=date>{L(b[1])}</p>")
            elif k == "box":  # a box score: each club's hitters, then its pitchers
                pl_ = lambda p, text=None: (need.add(p), f"<a class=pl href='#p-{p:x}'>"
                                                          f"{e(text or news['names'].get(p) or db.name(p) or '?')}</a>")[1]
                out.append("<h2>Box score</h2>" + box_html(b[1], db, lg, pl_))
        others = [o for o in arts if o is not a and set(o["teams"]) & set(a["teams"])][:5]
        if others:
            out.append("<h2>More stories</h2><ul class=list>" + "".join(
                f"<li><a href='#{o['id']}'>{e(o['head'])}</a> <span class=date>{short(day(o['day']))}</span></li>"
                for o in others) + "</ul>")
        out.append("<p class=date>Written from your save: the game keeps no box scores, so a game story is told from "
                   "the line score, the standings and the season's numbers.</p>"
                   if a["kind"] == "Game story" and not any(b[0] == "box" for b in a["blocks"]) else "")
        out.append("</div></div></div>")
    # every story
    kinds = []
    for a in arts:
        if a["kind"] not in kinds:
            kinds.append(a["kind"])
    out.append("<div class=teampage id=stories><a class=back href='#top'>&lsaquo; Back to the front page</a>"
               f"<div class=mod><div class=mh>All stories</div><div class=mb><p class=date>{len(arts)} stories, the "
               "newest first.</p>")
    plural = {"Game story": "Game stories", "Trade": "Trades", "Signing": "Signings", "Call-up": "Call-ups",
              "Offseason": "Offseason previews"}
    for kd in kinds:
        these = [a for a in arts if a["kind"] == kd]
        if kd == "Offseason":  # (a club each: one line of them)
            out.append(f"<h3>{plural[kd]}</h3><p>" + " &middot; ".join(
                f"<a href='#{a['id']}'>{e(db.club(a['teams'][0]))}</a>" for a in
                sorted(these, key=lambda a: db.club(a["teams"][0]))) + "</p>")
            continue
        out.append(f"<h3>{e(plural.get(kd, kd))} ({len(these)})</h3><ul class=list>" + "".join(
            f"<li><span class=date>{short(day(a['day']))}:</span> <a href='#{a['id']}'>{e(a['head'])}</a></li>"
            for a in these[:40]) + "</ul>")
    out.append("</div></div></div>")
    return "".join(out)


def player_data(news, keys):
    """The players' pages, as data the page fills in (one template, not a page each): {hex key: {n name, pos, t
    franchise index or -1, b 1 for a hitter, bio, rows [[year, team index, ...]], news [[date, kind, head, body]]}}.
    A hitter's row: AB, H, HR, RBI, R, SB, BB, SO, TB, SF; a pitcher's: G, W, L, SV, outs, ER, SO, BB (FORMAT_NOTES
    3.6)."""
    import json
    db = news["db"]
    hist = news["history"]
    stats = news["stats"] or {}
    on = {k: db.franchises[i] for i, ks in news["rosters"].items() for k in ks if i < len(db.franchises)}
    now = (news["today"] or day(min((g["day"] for g in news["games"]), default=21000))).year
    # each player's games from the box scores, newest first: [date, the opponent ("at" or "vs."), the score, then a
    # hitter's AB, R, H, RBI, HR, BB, SO or a pitcher's IP, H, R, ER, BB, SO and decision]
    honors_of = collections.defaultdict(list)  # (each player's players of the week and month: the ledger's and this
    # edition's, newest first)
    hon = list(news.get("honors") or [])
    for kind_, src in (("week", news.get("week")), ("month", news.get("month"))):
        if src and (kind_ == "month" or src["days"] <= 8):
            until_ = (f"{src['year']}-{src['month']:02d}" if kind_ == "month" else
                      (src["since"] - DAY0).days + src["days"])
            for lgi, b_ in src["leagues"].items():
                if not any(h_["kind"] == kind_ and h_["league"] == lgi and h_["until"] == until_ for h_ in hon):
                    hon.append(dict(kind=kind_, league=lgi, until=until_, hitter=(b_.get("hitter") or [None])[0],
                                    pitcher=(b_.get("pitcher") or [None])[0]))
    def when_n(h_):  # (a day number either way, for the order)
        if h_["kind"] == "month":
            y_, m_ = map(int, str(h_["until"]).split("-"))
            return (datetime.date(y_, m_, 28) - DAY0).days
        return int(h_["until"])
    for h_ in sorted(hon, key=when_n, reverse=True):
        lg_ = ("AL", "NL")[h_["league"]]
        if h_["kind"] == "month":
            y_, m_ = map(int, str(h_["until"]).split("-"))
            when_ = f"{datetime.date(y_, m_, 1).strftime('%B')} {y_}"
        else:
            d_ = day(int(h_["until"]))
            when_ = f"week ending {d_.strftime('%B')} {d_.day}, {d_.year}"
        for role_, k_ in (("Player", h_.get("hitter")), ("Pitcher", h_.get("pitcher"))):
            if k_:
                honors_of[k_].append(f"{lg_} {role_} of the {'Month' if h_['kind'] == 'month' else 'Week'}, {when_}")
    for y_, v_ in sorted(((news.get("archive") or {}).get("seasons") or {}).items(), reverse=True):
        big_ = []  # (the archive's awards and Series MVPs: first on his list)
        for lgi_, aw_ in (v_.get("awards") or {}).items():
            for prize_, row_ in aw_.items():
                big_.append((row_[0], f"{('AL', 'NL')[int(lgi_)]} {'Rookie of the Year' if prize_ == 'Rookie' else prize_}, {y_}"))
        for x_ in v_.get("postseason") or []:
            if x_.get("mvp"):
                big_.append((x_["mvp"], f"{x_['name']} MVP, {y_}"))
        for k_ in v_.get("champion_roster") or []:
            big_.append((k_, f"World Series champion, {y_}"))
        for k_, txt_ in big_:
            honors_of[k_].insert(0, txt_)
    # each player's postseason career, from the box scores of every postseason game League News has (the archive's
    # series' games, and this postseason's)
    post_keys = {tuple(gk) for v_ in ((news.get("archive") or {}).get("seasons") or {}).values()
                 for x_ in v_.get("postseason") or [] for gk in x_.get("games") or []}
    post_keys |= {game_key(g) for sr in news.get("playoffs") or [] for g in sr["games"] if g["played"]}
    pb, pp_ = collections.defaultdict(lambda: [0] * 8), collections.defaultdict(lambda: [0] * 6)
    for gk in post_keys:
        bx = (news.get("box") or {}).get(gk)
        if not bx:
            continue
        for rows in bx["bat"].values():
            for r in rows:
                v = pb[r[0]]
                v[0] += 1
                for i in range(1, 8):
                    v[i] += r[i]
        for rows in bx["pit"].values():
            for r in rows:
                v = pp_[r[0]]
                v[0] += 1
                v[1] += r[1]
                v[2] += r[4]
                v[3] += r[6]
                v[4] += 1 if len(r) > 7 and r[7] == "W" else 0
                v[5] += 1 if len(r) > 7 and r[7] == "L" else 0
    post_line = {}
    for k, v in pb.items():
        if v[1]:
            post_line[k] = (f"{v[0]} game{'s' if v[0] != 1 else ''}: {v[3]}-for-{v[1]} ({rate3(v[3] / v[1])}), "
                            f"{v[5]} HR, {v[4]} RBI, {v[2]} runs")
    for k, v in pp_.items():
        if v[1]:
            post_line[k] = (f"{v[0]} game{'s' if v[0] != 1 else ''}: {v[4]}-{v[5]}, {27 * v[2] / v[1]:.2f} ERA in "
                            f"{v[1] // 3}{' ' + str(v[1] % 3) + '/3' if v[1] % 3 else ''} innings, {v[3]} strikeouts")
    logs = collections.defaultdict(list)
    games_ = {game_key(g): g for g in news["games"] if g.get("played")}
    for key_, bx in sorted((news.get("box") or {}).items(), key=lambda kv: -kv[0][0]):
        g = games_.get(key_)
        if not g:
            continue
        for kind_ in ("bat", "pit"):
            for t, rows in bx[kind_].items():
                home = t == g["home"]
                opp = g["away"] if home else g["home"]
                mine, theirs = (g["hr"], g["ar"]) if home else (g["ar"], g["hr"])
                res = f"{'W' if mine > theirs else 'L'} {mine}-{theirs}"
                for r in rows:
                    if len(logs[(r[0], kind_)]) >= 10:
                        continue
                    d_ = day(g["day"])
                    if kind_ == "bat":
                        cells = list(r[1:8])
                    else:
                        cells = [f"{r[1] // 3}.{r[1] % 3}"] + ["&ndash;" if v is None else v for v in r[2:7]] + \
                            [r[7] if len(r) > 7 else ""]
                    logs[(r[0], kind_)].append([f"{d_.month}/{d_.day}", ("vs. " if home else "at ") +
                                                db.short(opp), res] + cells)
    about = collections.defaultdict(list)
    for st in sorted(news["stories"], key=lambda st: -st["day"]):
        for k in st["players"]:
            if len(about[k]) < 6:
                about[k].append([f"{day(st['day']).month}/{day(st['day']).day}", st["kind"], st["head"], st["body"]])
    out = {}
    for k in keys:
        rows = hist.get(k, [])
        hitter = sum(r["batter"] for r in rows) * 2 >= len(rows) if rows else db.pos(k) not in ("RHP", "LHP")
        # where he is: a big-league roster, else his latest trade or move, else this season's line, else his last row
        farm = None
        team = on.get(k)
        if team is None and any(k in st["players"] for st in news["trades"] + news["moves"]):
            farm = news["team_of"].get(k)
        if team is None and farm is None:
            farm = getattr(stats.get("bat" if hitter else "pit", {}).get(k), "team", None)
            if farm is None and rows:
                farm = db.team_at(rows[-1]["team"])
        if team is None and farm is not None:
            team = db.org_of.get(farm, farm)
            if farm == team:
                farm = None
        cells = []
        for r in sorted(rows, key=lambda r: r["year"]):
            x = r["stats"]
            norm = (news["norms"].get((r["year"], int(db.teams.get(db.franchises[r["team"]], {}).get(4, -1))))
                    if r["team"] < len(db.franchises) else None)
            plus = ops_plus(x, norm) if r["batter"] else era_plus(x, norm)
            cells.append([r["year"], r["team"]] + ([x["ab"], x["h"], x["hr"], x["rbi"], x["r"], x["sb"], x["bb"],
                                                    x["so"], x["tb"], x["sf"]] if r["batter"]
                         else [x["g"], x["w"], x["l"], x["sv"], x["outs"], x["er"], x["so"], x["bb"]]) + [plus])
        p = db.players.get(k, {})
        bio = []
        if p:
            num = lambda c: int(p.get(c) or 0) if str(p.get(c) or "").isdigit() else None
            if num(2) is not None:
                bio.append(f"#{num(2)}")
            if num(3) is not None:
                bio.append(f"Bats {['right', 'left', 'both'][min(num(3), 2)]}")
            if num(4) is not None:
                bio.append(f"Throws {'left' if num(4) == 1 else 'right'}")
            if num(45):  # the birth date, in days from 1948-01-01 (as the schedule's dates)
                born = DAY0 + datetime.timedelta(days=num(45))
                ref = news["today"] or datetime.date(now, 4, 1)
                bio.append(f"Age {ref.year - born.year - ((ref.month, ref.day) < (born.month, born.day))}")
        else:
            bio.append("Created in this dynasty")
        if k in news.get("contracts", {}):  # the save's own: re-signings and new deals included
            pay, years = news["contracts"][k]
            money = f"${pay / 1e6:.2f}M" if pay >= 1_000_000 else f"${pay // 1000}K"
            bio.append(f"Contract: {money} a year, {years} year{'s' if years > 1 else ''} left (through "
                       f"{now + years - 1})")
        deals_ = []  # (his contracts as League News has seen them, newest first: deals_of)
        for d_ in reversed(deals_of(news.get("archive"), k)):
            money_ = f"${d_['pay'] / 1e6:.2f}M" if d_["pay"] >= 1_000_000 else f"${d_['pay'] // 1000}K"
            club_ = db.club(d_["team"]) if d_["team"] in db.franchises else ""
            thru_ = d_["season"] + d_["years"] - 1
            if d_["kind"] is None:
                deals_.append(f"{d_['season']}: {money_} a year" + (f" with the {club_}" if club_ else "") +
                              f" through {thru_}" + (" (set in the Save Editor)" if d_.get("edited") else " (already signed)") +
                              (f"; traded to the {db.club(d_['now'])}" if d_.get("now") in db.franchises else ""))
                continue
            what_ = {"extended": "extension", "re-signed": "re-signed", "signed": "signed",
                     "renewed": "one-year deal"}[d_["kind"]]
            yrs_ = f"{d_['years']} year{'s' if d_['years'] != 1 else ''}"
            deals_.append(f"{d_['season']}: " + (
                f"signed with the {club_}, {yrs_} at {money_} a year" if d_["kind"] == "signed" else
                f"re-signed with the {club_}, {yrs_} at {money_} a year" if d_["kind"] == "re-signed" else
                f"{yrs_} extension with the {club_}, {money_} a year" if d_["kind"] == "extended" else
                f"one-year deal with the {club_}, {money_}") + (f" (through {thru_})" if d_["years"] > 1 else "")
                + (f"; traded to the {db.club(d_['now'])}" if d_.get("now") and d_["now"] in db.franchises else ""))
        status = []
        for st in news["injuries"]:
            if k in st["players"]:
                status.append(["Injury", st["body"]])
        moves = [st for st in news["trades"] + news["moves"] if k in st["players"]]
        if moves:
            last = max(moves, key=lambda st: st["day"])
            status.append([f"Latest move ({day(last['day']).month}/{day(last['day']).day})", last["body"]])
        # (his own outfield spot, as the game lists him: "RF (secondary: OF)")
        place = (FIELD.get(listed_code(db, k)) if hitter else None) or db.pos(k) or ("" if hitter else "Pitcher")
        also = second_label(db, k)
        out[f"{k:x}"] = dict(n=news["names"].get(k) or db.name(k) or "?", pos=place + (f" (secondary: {also})" if also and also != place else ""),
                             t=db.franchises.index(team) if team in db.franchises else -1, b=int(hitter),
                             bio=" &middot; ".join(bio), rows=cells, news=about.get(k, []), status=status,
                             gl=logs.get((k, "bat" if hitter else "pit"), []), hn=honors_of.get(k, []), ct=deals_,
                             ps=post_line.get(k, ""),
                             f=f"{db.full(farm)}, {db.level(farm)}" if farm else "", **_career_bits(news, k, hitter))
        ph = photo_of(db, k)
        if ph is not None and news.get("faces_url") is not None:
            out[f"{k:x}"]["ph"] = ph
            news.setdefault("photos", set()).add(ph)
    return json.dumps(out, separators=(",", ":")).replace("</", "<\\/")


def _career_bits(news, k, hitter):
    """car: his whole big-league career (the history keeps 16 seasons) as the career table's columns; ms: the next
    marks within sight"""
    car = (news.get("careers") or {}).get("bat" if hitter else "pit", {}).get(k)
    if not car:
        return dict(car=None, ms=[])
    cols = ["g", "ab", "h", "hr", "rbi", "r", "sb"] if hitter else ["g", "w", "l", "sv", "outs", "er", "so", "bb"]
    ms = []
    for side, stat, label, marks, reach in MILESTONES:
        if (side == "bat") != hitter:
            continue
        nxt = next((m for m in marks if m > car[stat]), None)
        if nxt is not None and nxt - car[stat] <= 3 * reach:
            ms.append(f"{nxt - car[stat]} {label} from {nxt:,}")
        rows = (news.get("all_time") or {}).get(label, [])
        if any(r[2] == k for r in rows):
            ms.append(f"{_ord(all_time_rank(rows, car[stat]))} all-time in {label}")
    return dict(car=[car[c] for c in cols], ms=ms)


def team_table(db):
    """[[short name, franchise index or -1]] for the history rows' team bytes"""
    import json
    out = []
    for i in range(126):
        t = db.team_at(i)
        if t is None:
            break
        org = db.org_of.get(t, t)
        out.append([db.short(t) if t in db.franchises else db.city(t),
                    db.franchises.index(org) if org in db.franchises else -1])
    return json.dumps(out, separators=(",", ":")).replace("</", "<\\/")


def stats_page(news, lg, PL, TM):
    """#stats: every big-leaguer's season so far, a table each for AL/NL hitting and pitching, sorted by a click on
    a column (qualified players first shown: 2.7 at-bats a team game, an inning every three team games)."""
    db = news["db"]
    st = news["stats"]
    if not st:
        return ""
    games = st["games"]
    year = f"{st['year']} " if st["last_season"] or st["final"] else ""

    def td(v, text=None):
        return f"<td data-v='{v}'>{text if text is not None else v}</td>"
    out = [f"<div class=teampage id=stats><a class=back href='#top'>&lsaquo; Back to the front page</a>"
           f"<div class=mod><div class=mh>{year}League leaders</div><div class=tabs>"
           + "".join(f"<button data-g=sl data-i={i} onclick='pickstats({i},null)'>{n}</button>"
                     for i, n in enumerate(("American League", "National League")))
           + "</div><div class=subtabs>" + "".join(f"<button data-g=sk data-i={i} onclick='pickstats(null,{i})'>{n}</button>"
                                                 for i, n in enumerate(("Hitting", "Pitching")))
           + "</div><div class=mb><label class=date><input type=checkbox onchange=\"document.getElementById('stats')"
             ".classList.toggle('all',this.checked);renumber()\"> Show players who don't qualify</label>"
             " <span class=date>&middot; Click a column to sort by it.</span>"]
    heads = (["#", "Player", "Team", "G", "AB", "R", "H", "HR", "RBI", "SB", "BB", "SO", "AVG", "OBP", "SLG", "OPS",
              "OPS+"], ["#", "Player", "Team", "G", "W", "L", "SV", "IP", "ER", "BB", "SO", "ERA", "ERA+", "K/9"])
    norm = lambda t: news["norms"].get((st["year"], int(db.teams.get(t, {}).get(4, -1))))
    for lgi in (0, 1):
        for kind in (0, 1):
            src = st["bat"] if kind == 0 else st["pit"]
            rows = [(k, x) for k, x in src.items() if int(db.teams.get(x.team, {}).get(4, -1)) == lgi
                    and (x["ab"] if kind == 0 else x["outs"])]
            sort_col = 12 if kind == 0 else 11
            out.append(f"<div class=spane id=sp{lgi}{kind}><table class=stats><thead><tr>" + "".join(
                f"<th onclick='sortT(this)'{' data-def=1' if i == sort_col else ''}>{h}</th>" for i, h in enumerate(heads[kind]))
                + "</tr></thead><tbody>")
            for k, x in rows:
                t = x.team
                team = f"{lg(t)}{TM(t, db.short(t))}"
                if kind == 0:
                    q = x["ab"] >= 2.7 * games.get(t, 0)
                    avg, ob, sl = x["h"] / x["ab"], obp(x), slg(x)
                    cells = (td(x["g"]) + td(x["ab"]) + td(x["r"]) + td(x["h"]) + td(x["hr"]) + td(x["rbi"]) + td(x["sb"])
                             + td(x["bb"]) + td(x["so"]) + td(f"{avg:.4f}", rate3(avg)) + td(f"{ob:.4f}", rate3(ob))
                             + td(f"{sl:.4f}", rate3(sl)) + td(f"{ob + sl:.4f}", rate3(ob + sl)))
                    op = ops_plus(x, norm(t))
                    cells += td(op if op is not None else -999, op if op is not None else "&ndash;")
                else:
                    q = x["outs"] >= games.get(t, 0)
                    era = 27 * x["er"] / x["outs"]
                    k9 = 27 * x["so"] / x["outs"]
                    cells = (td(x["g"]) + td(x["w"]) + td(x["l"]) + td(x["sv"])
                             + td(x["outs"], f"{x['outs'] // 3}.{x['outs'] % 3}") + td(x["er"]) + td(x["bb"]) + td(x["so"])
                             + td(f"{-era + x['outs'] / 1e6:.6f}", f"{era:.2f}"))
                    ep = era_plus(x, norm(t))
                    cells += td(ep if ep is not None else (9999 if not x["er"] else -1),
                                ep if ep is not None else ("&infin;" if not x["er"] else "&ndash;"))
                    cells += td(f"{k9:.4f}", f"{k9:.1f}")
                cls = ("" if q else "nq") + (" mine" if t == news["user"] else "")
                name = news["names"].get(k) or db.name(k) or "?"
                out.append(f"<tr class='{cls.strip()}'><td></td><td data-v=\"{html.escape(name)}\">{PL(k)}</td>"
                           f"<td data-v='{db.short(t)}'>{team}</td>{cells}</tr>")
            out.append("</tbody></table></div>")
    out.append("</div></div></div>")
    return "".join(out)


def transactions_page(news, lg, story):
    """#transactions: every trade and roster move the save and the game's backups of it hold, newest first by day,
    filtered by club and by kind."""
    db, e = news["db"], html.escape
    items = sorted(news["trades"] + news["moves"], key=lambda s_: -s_["day"])
    kinds = ("Trade", "Signed", "Call-up", "Sent down", "Farm move", "Assigned")
    have = collections.Counter(s_["sub"] for s_ in items)
    n_back = news.get("from_backups", 0)
    since = f" since {day(items[-1]['day']).strftime('%B')} {day(items[-1]['day']).day}, {day(items[-1]['day']).year}" \
        if items else ""
    out = [f"<div class=teampage id=transactions><a class=back href='#top'>&lsaquo; Back to the front page</a>"
           f"<div class=mod><div class=mh>Transactions</div><div class=mb><p class=date>{len(items)} moves{since}"
           + (f", from this save and {n_back} of the game's backups of it" if n_back else "") + "."
           + (" <a href='#trade'>Try a deal in the Trade Machine &rsaquo;</a>" if (news.get("machine") or {}).get("players")
              else "") + "</p>"
           "<div class=tfilter><select id=tteam onchange='filterT()'><option value=''>All clubs</option>"]
    for t in sorted(db.franchises, key=db.city):
        out.append(f"<option value='{db.franchises.index(t)}'>{e(db.city(t))} {e(db.club(t))}</option>")
    out.append("</select> <span class=tk><button data-g=tk data-i=all class=on onclick=\"pickT('all')\">All</button>")
    for k in kinds:
        if have[k]:
            label = {"Trade": "Trades", "Signed": "Signings", "Call-up": "Call-ups", "Farm move": "Farm moves"}.get(k, k)
            out.append(f"<button data-g=tk data-i='{k}' onclick=\"pickT('{k}')\">{label} ({have[k]})</button>")
    out.append("</span></div><div id=tlist>")
    last_day = None
    for s_ in items:
        if s_["day"] != last_day:
            if last_day is not None:
                out.append("</ul></div>")
            d = day(s_["day"])
            out.append(f"<div class=tday><h3>{d.strftime('%A, %B')} {d.day}, {d.year}</h3><ul class=list>")
            last_day = s_["day"]
        orgs = " ".join(str(db.franchises.index(t)) for t in set(s_["teams"]) if t in db.franchises)
        out.append(f"<li data-t=' {orgs} ' data-k='{e(s_['sub'])}'><span class=kind>{e(s_['sub'])}</span> {story(s_)}</li>")
    if last_day is not None:
        out.append("</ul></div>")
    if not items:
        out.append("<p>No transactions yet.</p>")
    out.append("<p id=tnone class=date style='display:none'>None of those.</p></div></div></div></div>")
    return "".join(out)


FARM_CATS = (("AVG", "Average"), ("HR", "Home runs"), ("RBI", "RBIs"), ("OPS", "OPS"), ("SB", "Stolen bases"),
             ("W", "Wins"), ("ERA", "ERA"), ("SO", "Strikeouts"), ("SV", "Saves"))


def farm_page(news, lg, PL):
    """#farm: the top prospects' lines, then each level's leaders"""
    f = news.get("farm") or {}
    if not f:
        return ""
    db, e = news["db"], html.escape
    org = lambda t: db.org_of.get(t, t)
    out = ["<div class=teampage id=farm><a class=back href='#top'>&lsaquo; Back to the front page</a>"
           "<div class=mod><div class=mh>Farm report: top prospects</div><div class=mb><p class=date>The farm "
           "clubs' best young players this season: the game's top prospects, the dynasty's own draftees and anyone "
           "23 or under, ranked by how they're hitting or pitching at their level.</p><table class=stats><thead><tr>"
           "<th>#</th><th>Player</th><th>Pos</th><th>Age</th><th>Club</th><th>Organization</th><th>This season</th>"
           "</tr></thead><tbody>"]
    for n, (k, t, age, text) in enumerate(f["prospects"], 1):
        out.append(f"<tr><td>{n}</td><td>{PL(k)}</td><td>{e(db.pos(k) or ('P' if 'ERA' in text else ''))}</td><td>{age if age is not None else ''}</td>"
                   f"<td>{e(db.tag(t))}</td><td>{lg(org(t))}<a href='#team-{db.franchises.index(org(t))}'>"
                   f"{e(db.club(org(t)))}</a></td><td>{e(text)}</td></tr>")
    if not f["prospects"]:
        out.append("<tr><td colspan=7>No one has played enough yet.</td></tr>")
    out.append("</tbody></table></div></div>")
    for lv in ("AAA", "AA", "A"):
        cats = f["levels"].get(lv) or {}
        if not any(cats.values()):
            continue
        out.append(f"<div class=mod><div class=mh>{'Class A' if lv == 'A' else lv} leaders</div><div class=mb>"
                   "<div class=races>")
        for c, title in FARM_CATS:
            if not cats.get(c):
                continue
            out.append(f"<div><h3>{title}</h3><table class=res>")
            for k, t, text in cats[c]:
                out.append(f"<tr><td>{lg(org(t))}{PL(k)}</td><td>{e(db.city(t))}</td><td>{text}</td></tr>")
            out.append("</table></div>")
        out.append("</div></div></div>")
    out.append("</div>")
    return "".join(out)


def farm_box(news, t, PL):
    """A club's farm teams this season: each one's best hitters and pitchers (a team page's box)"""
    f = news.get("farm") or {}
    db, e = news["db"], html.escape
    mine = sorted((x for x in f.get("teams", {}) if db.org_of.get(x) == t), key=lambda x: ("AAA", "AA", "A").index(db.levels[x]))
    if not mine:
        return ""
    out = ["<div class=mod><div class=mh>Down on the farm</div><div class=mb><table class=res>"]
    for x in mine:
        v = f["teams"][x]
        g = v["games"]
        bats = sorted((kv for kv in v["bat"].items() if kv[1]["ab"] >= 1.5 * g),
                      key=lambda kv: -(obp(kv[1]) + slg(kv[1])))[:3]
        arms = sorted((kv for kv in v["pit"].items() if kv[1]["outs"] >= 1.2 * g),
                      key=lambda kv: kv[1]["er"] / kv[1]["outs"])[:2]
        out.append(f"<tr><th colspan=3>{e(db.full(x))} ({db.levels[x]})</th></tr>")
        for k, s in bats:
            out.append(f"<tr><td>{PL(k)}</td><td>{e(db.pos(k))}</td><td>{rate3(s['h'] / s['ab'])}, {s['hr']} HR, "
                       f"{s['rbi']} RBI, {rate3(obp(s) + slg(s))} OPS</td></tr>")
        for k, s in arms:
            out.append(f"<tr><td>{PL(k)}</td><td>{e(db.pos(k) or 'P')}</td><td>{s['w']}-{s['l']}"
                       + (f", {s['sv']} SV" if s["sv"] else "") + f", {27 * s['er'] / s['outs']:.2f} ERA, "
                       f"{s['so']} K</td></tr>")
        if not bats and not arms:
            out.append("<tr><td colspan=3>No regulars yet.</td></tr>")
    out.append("</table><a href='#farm'>Farm report &rsaquo;</a></div></div>")
    return "".join(out)


def _move(r):
    """▲3 / ▼2 / – against the rank a week before"""
    if not r["was"] or r["was"] == r["rank"]:
        return "<span class=mv>&ndash;</span>"
    up = r["was"] > r["rank"]
    return f"<span class='mv {'up' if up else 'dn'}'>{'&#9650;' if up else '&#9660;'}{abs(r['was'] - r['rank'])}</span>"


def power_note(text, PL):
    return re.sub(r"\{P([0-9a-f]+)\}", lambda m: PL(int(m.group(1), 16)), text)


def power_page(news, lg, PL, TM):
    """#power: all 30 clubs, ranked, with the move since a week of games before"""
    rows = news.get("power") or []
    if not rows:
        return ""
    out = ["<div class=teampage id=power><a class=back href='#top'>&lsaquo; Back to the front page</a>"
           "<div class=mod><div class=mh>Power rankings</div><div class=mb><p class=date>Ranked on the record, the "
           "run differential and the last 10 games; the arrows compare with the rankings a week of games ago.</p>"
           "<table class='stats pwr'><thead><tr><th>#</th><th></th><th>Club</th><th>W-L</th><th>Diff</th>"
           "<th>Last 10</th><th>Streak</th><th>Last week</th><th></th></tr></thead><tbody>"]
    for r in rows:
        d = r["rs"] - r["ra"]
        out.append(f"<tr><td class=rk>{r['rank']}</td><td>{_move(r)}</td><td>{lg(r['team'])}{TM(r['team'])}</td>"
                   f"<td>{r['w']}-{r['l']}</td><td>{'+' if d > 0 else ''}{d}</td><td>{r['last10']}</td>"
                   f"<td>{r['streak']}</td><td>{r['was'] or '&ndash;'}</td><td class=note>{power_note(r['note'], PL)}"
                   "</td></tr>")
    out.append("</tbody></table></div></div></div>")
    return "".join(out).replace("<td>-", "<td>&minus;")


def trade_page(news):
    """#trade (#trade-<club>: with that club picked): the trade machine. Two clubs, a check by each player a club
    would give up, and what the deal looks like for each: a grade (what a club gets against what it gives, valued its
    way: a contender wants help now, a club out of it control and youth, as League News grades the real trades), the
    payroll it adds or takes away, and the players side by side. Past trades load from a menu, to see how they look
    now. The numbers are worked out here (articles05.trade_machine); the math runs in the browser"""
    m = news.get("machine")
    if not m or not m.get("players"):
        return ""
    data = json.dumps(m, separators=(",", ":")).replace("</", "<\\/")
    return (
        "<div class=teampage id=trade><a class=back href='#top'>&lsaquo; Back to the front page</a>"
        "<div class=mod><div class=mh>Trade Machine</div><div class=mb>"
        "<p style='margin:0 0 4px'>Build a deal before you make it. Pick two clubs, check the players each would "
        "give up, and see how it grades for both sides, what it does to each payroll, and how the players stack up: "
        "this season's line, OPS+ or ERA+, pay, how long he's signed and when he can leave.</p>"
        "<p class=date style='margin:0 0 6px'>Each side is graded its own way, like the trades in League News: a "
        "contender values what a player gives it now, a club out of the race his years of control and his youth. "
        "Player values come from this season, the two before it and his current ratings. Load a past trade to see "
        "how it looks today, or open the machine from a team page with that club picked.</p>"
        "<div class=tmtop><select id=tmpast onchange='tmLoad(this.value)'><option value=''>Load a past trade&hellip;"
        "</option></select> <button onclick='tmSwap()'>Swap sides</button> <button onclick='tmClear()'>Clear</button>"
        "</div><div id=tmsum></div></div></div>"
        "<div class=pair><div class=mod><div class=mh><select id=tma onchange=\"tmPick('a',this.value)\"></select>"
        "</div><div class=mb id=tmra></div></div><div class=mod><div class=mh><select id=tmb "
        "onchange=\"tmPick('b',this.value)\"></select></div><div class=mb id=tmrb></div></div></div></div>"
        f"<script type=application/json id=tmj>{data}</script>")


TRADE_CSS = """
.tmtop{margin:0 0 6px}.tmtop select,.tmtop button{font:11px Verdana,sans-serif}
.mh select{font:bold 11px Verdana,sans-serif;max-width:100%}
.tml{width:100%;border-collapse:collapse}.tml td{padding:2px 3px;border-bottom:1px dotted #ccc;vertical-align:top}
.tml tr.on td{background:#fff3b0}.tml tr.sec td{background:#eee;font-weight:bold;border:0}
.tml .n{white-space:nowrap}.tml small{color:#777}.tml td,#tmsum td,#tmsum th{text-align:left}
.tml td:last-child{text-align:right}.tml tr.sec td{text-align:left}#tmsum p{margin:4px 0}
.tmg{display:flex;gap:10px;margin:6px 0}.tmg>div{flex:1;border:1px solid #bbb;padding:6px}
.tmg b.gr{float:right;font:bold 26px/1 Arial,sans-serif;color:#006}
.tmbar{display:inline-block;height:8px;background:#36c;vertical-align:middle}
"""

TRADE_SCRIPT = r"""
var TMD=null,TMS={a:-1,b:-1,ga:[],gb:[]};
function tmD(){if(!TMD){TMD=JSON.parse(document.getElementById('tmj').textContent);TMD.by={};
TMD.players.forEach(function(p){TMD.by[p[0]]=p;});}return TMD;}
function tmE(s){return String(s).replace(/[&<>']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;'}[c];});}
function tmM(v){return v>=1e6?'$'+(v/1e6).toFixed(1)+'M':v?'$'+Math.floor(v/1000)+'K':'';}
function tmClub(i){var c=tmD().clubs[i];return c?c[3]:'';}
function tmWorth(i,p){var c=tmD().clubs[i],v=p[5],a=Math.min(p[6],5),age=p[4]||28;
if(c&&c[1])return v*(1+0.06*a);return v*(0.5+0.18*a)*(age<=26?1.15:age<=30?1:0.85);}
function tmGrade(r){var g=tmD().grades;for(var i=0;i<g.length;i++)if(r>g[i][0])return g[i][1];return g[g.length-1][1];}
function tmInit(){var d=tmD(),o='<option value=-1>Pick a club</option>';
d.clubs.slice().sort(function(x,y){return(x[2]+x[3])<(y[2]+y[3])?-1:1;}).forEach(function(c){
o+='<option value='+c[0]+'>'+tmE(c[2]+' '+c[3])+'</option>';});
document.getElementById('tma').innerHTML=o;document.getElementById('tmb').innerHTML=o;
var p='<option value="">Load a past trade&hellip;</option>';d.past.forEach(function(t,n){p+='<option value='+n+'>'+tmE(t[0])+'</option>';});
document.getElementById('tmpast').innerHTML=p;document.getElementById('tmpast').style.display=d.past.length?'':'none';}
function tmOpen(arg){if(!document.getElementById('tma').options.length)tmInit();
if(arg!==''&&arg!==undefined&&+arg!==TMS.a&&+arg!==TMS.b){TMS.a=+arg;TMS.ga=[];}tmDraw();}
function tmPick(s,v){TMS[s]=+v;TMS['g'+s]=[];tmDraw();}
function tmSwap(){var a=TMS.a,g=TMS.ga;TMS.a=TMS.b;TMS.ga=TMS.gb;TMS.b=a;TMS.gb=g;tmDraw();}
function tmClear(){TMS.ga=[];TMS.gb=[];document.getElementById('tmpast').value='';tmDraw();}
function tmLoad(n){if(n==='')return;var t=tmD().past[+n];TMS={a:t[1],b:t[2],ga:t[3].slice(),gb:t[4].slice()};tmDraw();}
function tmTog(s,k){var g=TMS['g'+s],i=g.indexOf(k);if(i<0)g.push(k);else g.splice(i,1);tmDraw();}
function tmRoster(s){var d=tmD(),i=TMS[s],g=TMS['g'+s];if(i<0)return '<p class=date>Pick a club.</p>';
var ps=d.players.filter(function(p){return p[1]==i||g.indexOf(p[0])>=0;});
var hit=ps.filter(function(p){return !/P/.test(p[3]);}),pit=ps.filter(function(p){return /P/.test(p[3]);});
var by=function(x,y){return y[5]-x[5];};hit.sort(by);pit.sort(by);
var h='<table class=tml>';[['Hitters',hit],['Pitchers',pit]].forEach(function(sec){if(!sec[1].length)return;
h+='<tr class=sec><td colspan=4>'+sec[0]+'</td></tr>';sec[1].forEach(function(p){var on=g.indexOf(p[0])>=0;
var away=p[1]!=i?' <small>('+(p[1]<0?'no longer in the majors':'now with the '+tmE(tmClub(p[1])))+')</small>':'';
h+='<tr class="'+(on?'on':'')+'"><td><input type=checkbox '+(on?'checked ':'')+'onclick="tmTog(\''+s+'\','+p[0]+')"></td>'
+'<td class=n><a href="#p-'+p[0]+'">'+tmE(p[2])+'</a>'+away+'<br><small>'+tmE(p[3])+', '+p[4]+'</small></td>'
+'<td>'+(p[10]?tmE(p[10]):'&ndash;')+(p[11]?'<br><small>'+tmE(p[11])+'</small>':'')+'</td>'
+'<td class=n>'+(tmM(p[8])||'')+'<br><small>'+(p[9]>1?'thru '+(d.year+p[9]-1):p[6]?'FA after '+p[7]:'FA after season')+'</small></td></tr>';});});
return h+'</table>';}
function tmDraw(){var d=tmD();document.getElementById('tma').value=TMS.a;document.getElementById('tmb').value=TMS.b;
document.getElementById('tmra').innerHTML=tmRoster('a');document.getElementById('tmrb').innerHTML=tmRoster('b');
var el=document.getElementById('tmsum');if(TMS.a<0||TMS.b<0||TMS.a==TMS.b){el.innerHTML='<p class=date>'+(TMS.a>=0&&TMS.a==TMS.b?'Pick two different clubs.':'Pick two clubs to start.')+'</p>';return;}
if(!TMS.ga.length&&!TMS.gb.length){el.innerHTML='<p class=date>Check the players each club would give up.</p>';return;}
var P=function(k){return d.by[k];},side=function(me,them,gave,got){
var gv=0,gt=0,pay=0;got.forEach(function(k){gt+=tmWorth(me,P(k));pay+=P(k)[8];});gave.forEach(function(k){gv+=tmWorth(me,P(k));pay-=P(k)[8];});
var r=(gt-gv)/Math.max(0.4,gt+gv);return{rel:r,grade:tmGrade(r),pay:pay,got:got};};
var A=side(TMS.a,TMS.b,TMS.ga,TMS.gb),B=side(TMS.b,TMS.a,TMS.gb,TMS.ga),nm=function(ks){return ks.map(function(k){return tmE(P(k)[2]);}).join(', ')||'nothing';};
var box=function(i,x){var c=d.clubs[i];return '<div><b class=gr>'+x.grade+'</b><b>The '+tmE(c[3])+' get</b><br>'+nm(x.got)
+'<br><small>Payroll: '+(x.pay>=0?'+':'&minus;')+tmM(Math.abs(x.pay)||0)+(x.pay?'':'$0')+' this season. '
+(c[1]?'In the race: they value help now.':'Out of the race: they value control and youth.')+'</small></div>';};
var gap=A.rel-B.rel,lean=Math.abs(gap)<0.15?'About even: both clubs can live with this one.':
'This one favors the '+tmE(tmClub(gap>0?TMS.a:TMS.b))+(Math.abs(gap)>0.6?', by a lot.':'.');
var rows='',all=TMS.ga.map(function(k){return[k,TMS.a];}).concat(TMS.gb.map(function(k){return[k,TMS.b];}));
var top=Math.max.apply(null,all.map(function(z){return P(z[0])[5];}).concat([0.01]));
all.forEach(function(z){var p=P(z[0]);rows+='<tr><td class=n>'+tmE(p[2])+'</td><td>to the '+tmE(tmClub(z[1]==TMS.a?TMS.b:TMS.a))+'</td><td>'+tmE(p[3])+'</td><td>'+p[4]+'</td>'
+'<td>'+(p[10]?tmE(p[10]):'&ndash;')+'</td><td>'+(p[11]?tmE(p[11]):'&ndash;')+'</td><td>'+(tmM(p[8])||'&ndash;')+'</td>'
+'<td>'+(p[9]>1?d.year+p[9]-1:'&ndash;')+'</td><td>'+(p[6]?p[7]:'this season')+'</td>'
+'<td><span class=tmbar style="width:'+Math.max(2,Math.round(60*p[5]/top))+'px"></span></td></tr>';});
el.innerHTML='<div class=tmg>'+box(TMS.a,A)+box(TMS.b,B)+'</div><p><b>'+lean+'</b></p>'
+'<table class=res><tr><th>Player</th><th>Goes</th><th>Pos</th><th>Age</th><th>Season</th><th>OPS+/ERA+</th><th>Pay</th><th>Signed thru</th><th>Free agent after</th><th>Value</th></tr>'+rows+'</table>';}
"""


def schedule_pages(news, lg, gid):
    """#sched-<n>: a club's whole season, month by month (results with the record after each, and the games to
    come), and its season series against every opponent"""
    db, e = news["db"], html.escape
    recapped = {gid(r["game"]) for _, rs in news["days"] for r in rs}
    out = []
    for i, t in enumerate(db.franchises):
        mine = sorted((g for g in news["games"] if t in (g["away"], g["home"])), key=lambda g: g["day"])
        if not mine:
            continue
        out.append(f"<div class=teampage id=sched-{i}><a class=back href='#team-{i}'>&lsaquo; Back to the "
                   f"{e(db.club(t))}</a><div class=mod><div class=mh>{e(db.full(t))}: "
                   f"{'postseason' if news['postseason'] else 'schedule and results'}</div><div class=mb><div class=sched>")
        w = l = 0
        series = collections.OrderedDict()
        month = None
        for g in mine:
            home = g["home"] == t
            opp = g["away"] if home else g["home"]
            sr = series.setdefault(opp, [0, 0, 0, 0, 0])  # won, lost, left, home games, road games
            sr[3 if home else 4] += 1
            d = day(g["day"])
            if (d.year, d.month) != month:
                if month:
                    out.append("</table></div>")
                month = (d.year, d.month)
                out.append(f"<div><h3>{d.strftime('%B')}</h3><table class=res>")
            vs = (f"{'vs.' if home else 'at'} {lg(opp)}<a href='#team-{db.franchises.index(opp)}'>"
                  f"{e(db.club(opp))}</a>")
            if g["played"]:
                us, them = (g["hr"], g["ar"]) if home else (g["ar"], g["hr"])
                won = us > them
                w, l = w + won, l + (not won)
                sr[0 if won else 1] += 1
                score = f"{us}-{them}" + (f" ({g['innings']})" if g["innings"] > 9 else "")
                link = f"<a href='#{gid(g)}'>{score}</a>" if gid(g) in recapped else score
                out.append(f"<tr><td>{d.month}/{d.day}</td><td>{vs}</td><td class={'w' if won else 'l'}>"
                           f"{'W' if won else 'L'}</td><td>{link}</td><td class=date>{w}-{l}</td></tr>")
            else:
                sr[2] += 1
                out.append(f"<tr class=later><td>{d.month}/{d.day}</td><td>{vs}</td><td></td>"
                           f"<td>{d.strftime('%a')}</td><td></td></tr>")
        out.append("</table></div></div></div></div>")
        out.append("<div class=mod><div class=mh>Season series</div><div class=mb><table class='res ser'><tr>"
                   "<th>Opponent</th><th>W</th><th>L</th><th>Left</th><th>Home</th><th>Road</th><th></th>"
                   + ("<th>Last 3 seasons</th>" if any(past_meetings(news, t, o)[0] for o in series) else "")
                   + "</tr>")
        any_past = "Last 3 seasons" in out[-1]
        order = sorted(series.items(), key=lambda kv: (int(db.teams[kv[0]].get(5, 9)) != int(db.teams[t].get(5, 9)),
                                                       int(db.teams[kv[0]].get(4, 9)) != int(db.teams[t].get(4, 9)),
                                                       db.city(kv[0])))
        def past_(opp):
            reg = past_meetings(news, t, opp)[0]
            return f"{sum(r[1] for r in reg)}-{sum(r[2] for r in reg)}" if reg else "&ndash;"
        for opp, (sw, sl, left, hg, rg) in order:
            if sw > sl and sw > (sl + left):
                note = "Won the series"
            elif sl > sw and sl > (sw + left):
                note = "Lost the series"
            elif not left and sw == sl:
                note = "Split"
            elif sw > sl:
                note = "Leads"
            elif sl > sw:
                note = "Trails"
            else:
                note = "Even" if sw else ""
            out.append(f"<tr><td>{lg(opp)}<a href='#team-{db.franchises.index(opp)}'>{e(db.full(opp))}</a></td>"
                       f"<td>{sw}</td><td>{sl}</td><td>{left}</td><td>{hg}</td><td>{rg}</td><td>{note}</td>"
                       + (f"<td>{past_(opp)}</td>" if any_past else "") + "</tr>")
        out.append("</table></div></div></div>")
    return "".join(out)


def playoffs_page(news, lg, TM, gid, PL=None):
    """#playoffs: the bracket (the AL's rounds on the left, the NL's on the right, the World Series between), then
    every series game by game, each linked to its recap"""
    rs = news.get("playoffs") or []
    if not rs:
        return ""
    db, e = news["db"], html.escape
    recapped = {gid(r["game"]) for _, x in news["days"] for r in x}

    def box(sr, title):
        if not sr:
            return f"<div class='pbox tbd'><div class=pt>{title}</div><div class=date>TBD</div></div>"
        rows = []
        for t in (sr["top"], sr["other"]):
            cls = "w" if sr["winner"] == t else ("out" if sr["winner"] else "")
            rows.append(f"<div class='pr {cls}'><span>{lg(t)}{TM(t)}</span><b>{sr['wins'][t]}</b></div>")
        return (f"<div class=pbox><a class=pt href='#ser-{rs.index(sr)}'>{sr['name']}</a>{''.join(rows)}"
                f"<div class=date>{e(series_line(sr, db.club))} &middot; <a href='#preview-{rs.index(sr)}'>Preview</a>"
                f"</div></div>")

    pick = lambda r, lgi: [x for x in rs if x["round"] == r and x["league"] == lgi]
    cols = [(pick(0, 0), "ALDS", 2), (pick(1, 0), "ALCS", 1), ([x for x in rs if x["round"] == 2], "World Series", 1),
            (pick(1, 1), "NLCS", 1), (pick(0, 1), "NLDS", 2)]
    out = ["<div class=teampage id=playoffs><a class=back href='#top'>&lsaquo; Back to the front page</a>"
           f"<div class=mod><div class=mh>{day(rs[0]['games'][0]['day']).year} Postseason</div><div class=mb>"
           "<div class=bracket>"]
    for found, title, n in cols:
        out.append("<div class=bcol>" + "".join(box(found[i] if i < len(found) else None, title) for i in range(n))
                   + "</div>")
    out.append("</div></div></div>")
    for i, sr in enumerate(rs):
        out.append(f"<div class=mod id=ser-{i}><div class=mh>{sr['name']}: {e(db.club(sr['top']))} vs. "
                   f"{e(db.club(sr['other']))}</div><div class=mb><p class=date>Best of {sr['best']}. "
                   f"{e(series_line(sr, db.club))}. <a href='#preview-{i}'>Series preview &rsaquo;</a></p>"
                   "<table class=res>")
        for n, g in enumerate(sr["games"], 1):
            d = day(g["day"])
            at = f"{lg(g['away'])}{TM(g['away'])} at {lg(g['home'])}{TM(g['home'])}"
            if g["played"]:
                aw = g["ar"] > g["hr"]
                score = (f"{e(db.short(g['away']))} {g['ar']}, {e(db.short(g['home']))} {g['hr']}"
                         + (f" ({g['innings']})" if g["innings"] > 9 else ""))
                score = f"<a href='#{gid(g)}'>{score}</a>" if gid(g) in recapped else score
                win = g["away"] if aw else g["home"]
                out.append(f"<tr><td>Game {n}</td><td>{d.strftime('%a')} {d.month}/{d.day}</td><td>{at}</td>"
                           f"<td><b>{score}</b></td><td>{e(db.club(win))} win</td></tr>")
            else:
                out.append(f"<tr class=later><td>Game {n}</td><td>{d.strftime('%a')} {d.month}/{d.day}</td>"
                           f"<td>{at}</td><td></td><td>{'if needed' if n > sr['best'] // 2 + 1 else ''}</td></tr>")
        out.append("</table></div></div>")
    out.append("</div>")
    out.append(preview_pages(news, lg, TM, PL))
    return "".join(out)


def preview_pages(news, lg, TM, PL=None):
    """#preview-<n>: each postseason series' preview: the two clubs side by side (record, how they got in, the team's
    hitting and pitching), the season series, then each club's best hitters, rotation and closer"""
    rs, pv = news.get("playoffs") or [], news.get("previews") or []
    db, e = news["db"], html.escape
    PLn = PL or (lambda k: e(news["names"].get(k) or db.name(k) or "?"))
    out = []
    for i, (sr, p) in enumerate(zip(rs, pv)):
        a, b = sr["top"], sr["other"]
        A, B = p["teams"][a], p["teams"][b]
        out.append(f"<div class=teampage id=preview-{i}><a class=back href='#playoffs'>&lsaquo; Back to the postseason"
                   f"</a><div class=mod><div class=mh>{sr['name']} preview: {e(db.club(a))} vs. {e(db.club(b))}</div>"
                   "<div class=mb><table class=res><tr><th></th>"
                   f"<th style='text-align:center'>{lg(a)}{TM(a)}</th><th style='text-align:center'>{lg(b)}{TM(b)}</th></tr>")
        rows = [("Record", lambda x: f"{x['record'][0]}-{x['record'][1]}" if x["record"] else "&ndash;"),
                ("Got in as", lambda x: e(x["how"]) or "&ndash;"),
                ("AVG/OBP/SLG", lambda x: f"{rate3(x['avg'])}/{rate3(x['obp'])}/{rate3(x['slg'])}"),
                ("Home runs", lambda x: str(x["hr"])),
                ("Team ERA", lambda x: f"{x['era']:.2f}")]
        for label, f in rows:
            if f(A) == f(B) == "&ndash;":  # (no regular-season backup to tell)
                continue
            out.append(f"<tr><td><b>{label}</b></td><td style='text-align:center'>{f(A)}</td>"
                       f"<td style='text-align:center'>{f(B)}</td></tr>")
        out.append("</table>")
        sz = p.get("season")
        if sz is not None:
            wa, wb = sz.get(a, 0), sz.get(b, 0)
            thru = f" (through {p['through'].month}/{p['through'].day})" if p.get("through") else ""
            line = ("They didn't meet in the regular season." if not wa + wb else
                    f"The season series was tied {wa}-{wb}{thru}." if wa == wb else
                    f"The {e(db.club(a if wa > wb else b))} won the season series {max(wa, wb)}-{min(wa, wb)}{thru}.")
            out.append(f"<p>{line}</p>")
        hist = history_line(news, a, b, lambda t: "the " + e(db.club(t)), october=True)
        if hist:
            out.append(f"<p>{hist}</p>")
        nxt = next((g for g in sr["games"] if not g["played"]), None)
        pr = (news.get("probables") or {}).get(game_key(nxt)) if nxt else None
        if pr:
            n_ = sr["games"].index(nxt) + 1
            sp_ = lambda t: (PLn(pr[t]) + (f" ({e(news['prob_line'][pr[t]])})" if pr[t] in (news.get("prob_line") or {}) else "")
                             if t in pr else "TBD")
            out.append(f"<p>Game {n_} probables: {sp_(nxt['away'])} for the {e(db.club(nxt['away']))}, "
                       f"{sp_(nxt['home'])} for the {e(db.club(nxt['home']))}.</p>")
        out.append(f"<p class=date>Best of {sr['best']}: {e(series_line(sr, db.club))}. "
                   f"<a href='#ser-{i}'>Every game &rsaquo;</a></p></div></div><div class=pair>")
        for t, x in ((a, A), (b, B)):
            out.append(f"<div class=mod><div class=mh>{e(db.club(t))}</div><div class=mb>"
                       "<p style='margin:0 0 2px'><b>Top hitters</b></p><ul class=list>"
                       + "".join(f"<li>{PLn(k)}: {e(line)}</li>" for k, line in x["hitters"])
                       + ("<li>&ndash;</li>" if not x["hitters"] else "") +
                       "</ul><p style='margin:8px 0 2px'><b>Rotation</b></p><ul class=list>"
                       + "".join(f"<li>{PLn(k)}: {e(line)}</li>" for k, line in x["rotation"])
                       + ("<li>&ndash;</li>" if not x["rotation"] else "") + "</ul>"
                       + (f"<p style='margin:8px 0 2px'><b>Closer</b></p><ul class=list><li>{PLn(x['closer'][0])}: "
                          f"{e(x['closer'][1])}</li></ul>" if x["closer"] else "") + "</div></div>")
        out.append("</div></div>")
    return "".join(out)


def milestones_page(news, lg, PL, TM):
    """#milestones: every active player within reach of a career mark, and the marks passed this season"""
    near, reached = news.get("milestones", ([], []))
    if not near and not reached:
        return ""
    db = news["db"]
    car = news.get("careers") or {}
    out = ["<div class=teampage id=milestones><a class=back href='#top'>&lsaquo; Back to the front page</a>"
           "<div class=mod><div class=mh>Milestone watch</div><div class=mb><p class=date>Career totals count every "
           "big-league season, the real ones and this dynasty's.</p><table class=stats><thead><tr><th>Player</th>"
           "<th>Club</th><th>Career</th><th>Next mark</th><th>To go</th></tr></thead><tbody>"]
    for k, t, label, m, gap in near:
        side, stat = next((x_[0], x_[1]) for x_ in MILESTONES if x_[2] == label)
        now = car.get(side, {}).get(k, {}).get(stat, m - gap)
        out.append(f"<tr><td>{PL(k)}</td><td>{lg(t)}{TM(t, db.short(t))}</td><td>{now:,} {label}</td><td>{m:,}</td>"
                   f"<td>{gap}</td></tr>")
    out.append("</tbody></table><p><a href='#alltime'>All-time leaders &rsaquo;</a></p></div>")
    climb = news.get("climbing") or []
    if climb:
        out.append("<div class=mh>Climbing the all-time lists</div><div class=mb><table class=stats><thead><tr>"
                   "<th>Player</th><th>Club</th><th>Next to pass</th><th>To go</th><th>Would be</th></tr></thead><tbody>")
        for k, t, label, n, tot, gap, rank in climb[:40]:
            out.append(f"<tr><td>{PL(k)}</td><td>{lg(t)}{TM(t, db.short(t))}</td><td>{html.escape(n)}, {tot:,} {label}"
                       f"</td><td>{gap}</td><td>{_ord(rank)} all-time</td></tr>")
        out.append("</tbody></table></div>")
    if reached:
        out.append("<div class=mh>Reached this season</div><div class=mb><table class=stats><thead><tr><th>Player</th>"
                   "<th>Club</th><th>Mark</th></tr></thead><tbody>")
        for k, t, label, m in reached:
            out.append(f"<tr><td>{PL(k)}</td><td>{lg(t)}{TM(t, db.short(t))}</td><td>{m:,} {label}</td></tr>")
        out.append("</tbody></table></div>")
    out.append("</div></div>")
    return "".join(out)


def history_page(news, lg, PL, TM):
    """The dynasty's history as League News has kept it (the ledger: archive_season): the champions, then each season
    (newest first) with its final standings, postseason, award winners, players of the month, big games and long
    injuries, and every trade. "" before there's any"""
    arch = news.get("archive") or {}
    seasons = arch.get("seasons") or {}
    if not seasons:
        return ""
    db, e = news["db"], html.escape
    nm = lambda k: (((arch.get("gone") or {}).get(str(k)) or [None])[0] or news["names"].get(k) or db.name(k) or
                    (arch.get("names") or {}).get(str(k)) or "?")
    pl = lambda k: PL(k, nm(k))
    club = lambda t: TM(int(t)) if int(t) in db.franchises else e(db.club(int(t)))
    short = lambda d: f"{AP_MONTHS[d.month - 1]} {d.day}"
    out = ["<div class=teampage id=history><a class=back href='#top'>&lsaquo; Back to the front page</a>",
           "<div class=mod><div class=mh>Dynasty history</div><div class=mb>",
           "<p class=date>Kept by League News as the seasons go by: the standings, postseasons and awards the game "
           "doesn't keep for past seasons.</p>"]
    champs = [(y, v) for y, v in sorted(seasons.items(), reverse=True) if v.get("champion")]
    if champs:
        out.append("<h2>Champions</h2><table class=res><tr><th>Year</th><th>World Series</th><th>Runner-up</th>"
                   "<th>Series MVP</th></tr>")
        for y, v in champs:
            ws = next((x for x in v.get("postseason", []) if x["name"] == "World Series"), {})
            res = f" ({max(ws.get('wins', {}).values() or [0])}-{min(ws.get('wins', {}).values() or [0])})" if ws else ""
            out.append(f"<tr><td>{y}</td><td>{lg(int(v['champion']))}{club(v['champion'])}{res}</td>"
                       f"<td>{club(v['runner_up']) if v.get('runner_up') else ''}</td>"
                       f"<td>{pl(ws['mvp']) if ws.get('mvp') else ''}</td></tr>")
        out.append("</table>")
    honors = arch.get("honors") or []
    for y, v in sorted(seasons.items(), reverse=True):
        out.append(f"<details{' open' if y == max(seasons) else ''}><summary><b>{y}</b>" +
                   (f" &middot; champion: {e(db.club(int(v['champion'])))}" if v.get("champion") else "") +
                   "</summary>")
        st = v.get("standings") or {}
        if st:
            out.append("<h3>Final standings</h3>" if v.get("champion") or v.get("postseason") else
                       "<h3>Standings</h3>")
            out.append("<div class=pair>")
            for dv in range(6):
                rows = sorted(((t, r) for t, r in st.items() if r[2] == dv), key=lambda z: (-z[1][0], z[1][1]))
                if not rows:
                    continue
                top = rows[0][1]
                out.append(f"<div class=mod><div class=mh>{DIVISIONS[dv]}</div><div class=mb><table class='res st'>"
                           "<tr><th></th><th>W</th><th>L</th><th>GB</th></tr>" + "".join(
                               f"<tr><td>{lg(int(t))}{club(t)}</td><td>{r[0]}</td><td>{r[1]}</td><td>"
                               f"{'&ndash;' if r is top or (r[0], r[1]) == (top[0], top[1]) else f'{((top[0] - r[0]) + (r[1] - top[1])) / 2:g}'}</td></tr>"
                               for t, r in rows) + "</table></div></div>")
            out.append("</div>")
        ps = v.get("postseason") or []
        if ps:
            out.append("<h3>Postseason</h3><ul class=heads>")
            for x in sorted(ps, key=lambda x: (x["round"], x.get("league") or 0)):
                w = x.get("winner")
                wins = x.get("wins", {})
                if w:
                    l_ = x["other"] if w == x["top"] else x["top"]
                    out.append(f"<li>{e(x['name'])}: {club(w)} over {club(l_)}, {wins.get(str(w), 0)}-"
                               f"{wins.get(str(l_), 0)}" + (f" (MVP: {pl(x['mvp'])})" if x.get("mvp") else "") + "</li>")
                else:
                    out.append(f"<li>{e(x['name'])}: {club(x['top'])} vs. {club(x['other'])}, "
                               f"{wins.get(str(x['top']), 0)}-{wins.get(str(x['other']), 0)} (in progress)</li>")
            out.append("</ul>")
        aw = v.get("awards") or {}
        if aw:
            out.append("<h3>Awards</h3><ul class=heads>")
            for lgi in sorted(aw):
                for prize in ("MVP", "Cy Young", "Rookie"):
                    if prize in aw[lgi]:
                        k, t = aw[lgi][prize][0], aw[lgi][prize][1]
                        out.append(f"<li>{('AL', 'NL')[int(lgi)]} {'Rookie of the Year' if prize == 'Rookie' else prize}: "
                                   f"{pl(k)} ({club(t)})</li>")
            out.append("</ul>")
        mon = [h_ for h_ in honors if h_["kind"] == "month" and str(h_["until"]).startswith(str(y))]
        if mon:
            out.append("<h3>Players of the month</h3><ul class=heads>")
            for h_ in sorted(mon, key=lambda h_: (h_["until"], h_["league"])):
                m_ = datetime.date(int(y), int(str(h_["until"])[5:7]), 1).strftime("%B")
                bits = [pl(h_[r_]) for r_ in ("hitter", "pitcher") if h_.get(r_)]
                out.append(f"<li>{m_}, {('AL', 'NL')[h_['league']]}: {' and '.join(bits)}</li>")
            out.append("</ul>")
        feats = v.get("feats") or []
        if feats:
            out.append(f"<h3>Big games</h3><ul class=heads>" + "".join(
                f"<li><span class=date>{short(day(f_['day']))}</span> {e(f_['head'])}</li>"
                for f_ in sorted(feats, key=lambda f_: -f_["day"])[:40]) + "</ul>")
        hurt = v.get("injuries") or []
        if hurt:
            out.append("<h3>Long injuries</h3><ul class=heads>" + "".join(
                f"<li><span class=date>{short(day(h_['day']))}</span> {e(h_['head'])}</li>"
                for h_ in sorted(hurt, key=lambda h_: -h_["day"])[:30]) + "</ul>")
        out.append("</details>")
    trades = arch.get("trades") or []
    big = [t_ for t_ in trades if all(sd["team"] in db.franchises for sd in t_["sides"])]
    if big:
        out.append(f"<details><summary><b>Every trade between big-league clubs</b> ({len(big)})</summary>"
                   "<ul class=heads>")
        for t_ in sorted(big, key=lambda t_: -t_["day"]):
            a_, b_ = t_["sides"]
            out.append(f"<li><span class=date>{short(day(t_['day']))}, {day(t_['day']).year}</span> {club(a_['team'])} sent "
                       + ", ".join(pl(k) for k in a_["players"]) + f" to {club(b_['team'])} for "
                       + (", ".join(pl(k) for k in b_["players"]) or "future considerations") + "</li>")
        out.append("</ul></details>")
    out.append("</div></div></div>")
    return "".join(out)


def alltime_page(news, lg, PL, TM):
    """#alltime: each stat's all-time leaders, the retired greats (through 2004) and the save's players together"""
    lists = news.get("all_time") or {}
    if not any(lists.values()):
        return ""
    db, on = news["db"], news.get("team_of") or {}
    out = ["<div class=teampage id=alltime><a class=back href='#top'>&lsaquo; Back to the front page</a>"
           "<div class=mod><div class=mh>All-time leaders</div><div class=mb><p class=date>Careers through this "
           "season. In gray, the greats who have retired, and Barry Bonds, who isn't in the game (his totals "
           "through 2004). The rest are your league's players: every big-league season counts, real and played.</p>"
           "<div class=atgrid>"]
    for _, _, label, _, _ in MILESTONES:
        rows = lists.get(label, [])[:25]
        out.append(f"<div><b>{label[:1].upper() + label[1:]}</b><table class=stats><thead><tr><th>Rank</th><th>Player</th>"
                   f"<th>Total</th></tr></thead><tbody>")
        for tot, n, k in rows:
            rank = all_time_rank(lists[label], tot)
            if k is None:
                out.append(f"<tr class=retired><td>{rank}</td><td>{html.escape(n)}</td><td>{tot:,}</td></tr>")
            else:
                t = on.get(k)
                club = lg(db.org_of.get(t, t)) if t in db.org_of or t in db.franchises else ""
                out.append(f"<tr><td>{rank}</td><td>{club}{PL(k)}</td><td>{tot:,}</td></tr>")
        out.append("</tbody></table></div>")
    out.append("</div></div></div></div>")
    return "".join(out)


AWARD_NAMES = (("MVP", "MVP"), ("Cy Young", "Cy Young"), ("Rookie", "Rookie of the Year"))


def awards_box(news, lg, PL, TM, most=5, page=False):
    """The award races: a front-page box (the top 5), or #awards (the top 10); AL/NL and the award as tabs"""
    A = news.get("awards") or {}
    if not any(A.get(l_, {}).get(a) for l_ in (0, 1) for a, _ in AWARD_NAMES):
        return ""
    db = news["db"]
    st = news["stats"] or {}
    over = st.get("final") or news["postseason"]
    title = f"{st.get('year', '')} awards: the season's best" if over else "Awards races"
    g = "awp" if page else "awf"
    out = [f"<div class=mod{' id=awardsbox' if not page else ''}><div class=mh>{title}</div><div class=tabs>"
           + "".join(f"<button data-g={g}l data-i={i} onclick=\"pickaw('{g}',{i},null)\">{n}</button>"
                     for i, n in enumerate(("American League", "National League")))
           + "</div><div class=subtabs>" + "".join(
               f"<button data-g={g}c data-i={i} onclick=\"pickaw('{g}',null,{i})\">{label}</button>"
               for i, (_, label) in enumerate(AWARD_NAMES)) + "</div><div class=mb>"]
    for l_ in (0, 1):
        for ci, (a, label) in enumerate(AWARD_NAMES):
            out.append(f"<div class='awpane {g}' id={g}{l_}{ci}><ol class=race>")
            for rank, (k, t, why) in enumerate(A.get(l_, {}).get(a, [])[:most], 1):
                out.append(f"<li{' class=mine' if t == news['user'] else ''}>{lg(t)}<b>{PL(k)}</b>, "
                           f"{TM(t, db.short(t))}<br><span class=date>{html.escape(why)}</span></li>")
            if not A.get(l_, {}).get(a):
                out.append("<li>No one qualifies yet.</li>")
            out.append("</ol></div>")
    out.append("<p class=date>Ranked as the game picks its winners: hitters by R + RBI + SB + 100 x OPS, pitchers "
               "by strikeouts, innings, wins, saves and ERA, both with star power and the club's wins. Rookies: under "
               "30, with 30 big-league games at most before this season (15 for a pitcher).</p>" if page else
               "<a class=more2 href='#awards'>The full races &rsaquo;</a>")
    out.append("</div></div>")
    return "".join(out)


def all_star_box(news, lg, PL, TM):
    """The All-Star vote (mid-May to the game): AL/NL and the positions as tabs, the players in line and the next
    few, your club's players marked, and where they stand"""
    V = news.get("all_star_votes") or {}
    if not V:
        return ""
    db, user = news["db"], news["user"]
    slots = dict(AS_SLOTS)
    pos = [p for p, _ in AS_SLOTS]
    g = "asv"
    out = ["<div class=mod id=allstarvote><div class=mh>All-Star vote</div><div class=tabs>"
           + "".join(f"<button data-g={g}l data-i={i} onclick=\"pickaw('{g}',{i},null)\">{n}</button>"
                     for i, n in enumerate(("American League", "National League")))
           + "</div><div class=subtabs>" + "".join(
               f"<button data-g={g}c data-i={i} onclick=\"pickaw('{g}',null,{i})\">{p}</button>"
               for i, p in enumerate(pos)) + "</div><div class=mb>"]
    mine = []
    for l_ in (0, 1):
        for ci, p in enumerate(pos):
            rows = V.get(l_, {}).get(p, [])
            out.append(f"<div class='awpane {g}' id={g}{l_}{ci}><ol class=race>")
            for i, (k, t, v) in enumerate(rows):
                if i == slots[p]:
                    out.append("<li class=date>Next in line</li>")
                cls = " ".join(c for c in ("mine" if t == user else "", "out" if i >= slots[p] else "") if c)
                out.append(f"<li{f' class={chr(39)}{cls}{chr(39)}' if cls else ''}>{lg(t)}<b>{PL(k)}</b>, "
                           f"{TM(t, db.short(t))} <span class=date>{v:,}</span></li>")
                if t == user and i < slots[p] + 2:
                    mine.append((p, i, k))
            if not rows:
                out.append("<li>No one qualifies yet.</li>")
            out.append("</ol></div>")
    if mine:
        bits = [f"{PL(k)}: {'in at ' + p if i < slots[p] else 'next in line at ' + p if i == slots[p] else 'two spots out at ' + p}"
                for p, i, k in mine]
        out.append(f"<p class=date><b>{html.escape(db.club(user))}:</b> {'; '.join(bits)}.</p>")
    out.append("<p class=date>As the game picks its All-Stars: two at each infield spot, six outfielders, five starters and four "
               "relievers, the saves leaders first. Votes: the game's All-Star score x 10,000.</p></div></div>")
    return "".join(out)


def awards_page(news, lg, PL, TM):
    box = awards_box(news, lg, PL, TM, most=10, page=True)
    return (f"<div class=teampage id=awards><a class=back href='#top'>&lsaquo; Back to the front page</a>{box}</div>"
            if box else "")


def past_meetings(news, a, b, n=3):
    """The two clubs' regular-season meetings in the seasons League News kept before this one, newest first:
    [(year, a's wins, b's wins)] (the last n seasons; n None: every one), and their postseason series in every kept
    season: [(year, series name, winner, winner's wins, loser's wins)]"""
    seasons = (news.get("archive") or {}).get("seasons") or {}
    cur = int((news.get("stats") or {}).get("year") or 0)
    lo, hi = sorted((a, b))
    reg, post = [], []
    for y_ in sorted((int(y) for y in seasons if str(y).isdigit() and (not cur or int(y) < cur)), reverse=True):
        v_ = seasons.get(str(y_)) or {}
        if n is None or (len(reg) < n and y_ >= (cur or y_) - n):
            m_ = (v_.get("h2h") or {}).get(f"{lo}-{hi}")
            if m_ and sum(m_):
                reg.append((y_, m_[0], m_[1]) if a == lo else (y_, m_[1], m_[0]))
        for x_ in v_.get("postseason") or []:
            if {x_["top"], x_["other"]} == {a, b} and x_.get("winner"):
                w_ = x_["winner"]
                l_ = b if w_ == a else a
                post.append((y_, x_["name"], w_, x_["wins"].get(str(w_), 0), x_["wins"].get(str(l_), 0)))
    return reg, post


def history_line(news, a, b, club, n=3, october=False):
    """A sentence or a few on the clubs' history: the last few seasons' meetings, their record over every season
    League News kept when it goes back further, and their postseason series (club(t): a club's name as it should
    read, e.g. "the Royals"; october: this is a postseason series, so it counts the meetings), or \"\""""
    reg, post = past_meetings(news, a, b, n)
    every = past_meetings(news, a, b, None)[0]
    cur = int((news.get("stats") or {}).get("year") or 0)
    seed = (a * 7 + b * 13 + cur) if isinstance(a, int) and isinstance(b, int) else 0
    pick = lambda *opts: opts[seed % len(opts)]
    Cap = lambda t_: club(t_)[0].upper() + club(t_)[1:]
    nums = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}
    num = lambda v: nums.get(v, str(v))
    ords = {2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh", 8: "eighth", 9: "ninth"}
    out = []
    if len(reg) == 1:
        y_, wa, wb = reg[0]
        when = "Last season" if cur and y_ == cur - 1 else f"In {y_}"
        if wa == wb:
            out.append(pick(f"{when} they split {wa + wb} meetings.", f"{when} the season series was even, "
                                                                       f"{wa}-{wb}."))
        else:
            w_, hi_, lo_ = (a, wa, wb) if wa > wb else (b, wb, wa)
            out.append(pick(f"{when} {club(w_)} took the season series {hi_}-{lo_}.",
                            f"{when} {club(w_)} won {hi_} of their {hi_ + lo_} meetings.",
                            f"{Cap(w_)} won the {y_} season series {hi_}-{lo_}.",
                            f"{Cap(w_)} had their number in {y_}, {hi_}-{lo_}.", f"In {y_}, {club(w_)} took the season series {hi_}-{lo_}.", f"{y_}'s season series went {hi_}-{lo_} to {club(w_)}."))
    elif reg:
        wa, wb = sum(r[1] for r in reg), sum(r[2] for r in reg)
        span = (f"the last {num(len(reg))} seasons" if cur and reg[-1][0] == cur - len(reg)
                else f"their last {num(len(reg))} season series")
        if wa == wb:
            out.append(f"They've split {wa + wb} games over {span} "
                       f"({', '.join(f'{x}-{y} in {y_}' for y_, x, y in reg)}).")
        else:
            w_ = a if wa > wb else b
            hi_, lo_ = max(wa, wb), min(wa, wb)
            each = ", ".join((f"{x}-{y}" if w_ == a else f"{y}-{x}") + f" in {y_}" for y_, x, y in reg)
            out.append(pick(f"Over {span}, {club(w_)} have won {hi_} of {hi_ + lo_} meetings ({each}).",
                            f"{Cap(w_)} have the edge over {span}, {hi_}-{lo_} ({each}).",
                            f"Across {span} it's {hi_}-{lo_} in favor of {club(w_)} ({each}).",
                            f"{Cap(w_)} have had the upper hand lately: {hi_}-{lo_} over {span} ({each}).", f"{Cap(w_)} lead {hi_}-{lo_} over {span} ({each}).", f"Over {span}: {club(w_)}, {hi_}-{lo_} ({each})."))
    if len(every) > len(reg) and len(every) >= 4:  # (the long view: every season League News kept)
        wa, wb = sum(r[1] for r in every), sum(r[2] for r in every)
        first = min(r[0] for r in every)
        if wa == wb:
            out.append(pick(f"Since {first}, they're dead even at {wa}-{wb}.",
                            f"All-time in the dynasty, it's {wa}-{wb}: as even as it gets."))
        else:
            w_ = a if wa > wb else b
            hi_, lo_ = max(wa, wb), min(wa, wb)
            # (the long view against the recent one: a rivalry that's turned)
            recent_w = (a if sum(r[1] for r in reg) > sum(r[2] for r in reg) else b
                        if sum(r[1] for r in reg) < sum(r[2] for r in reg) else None) if reg else None
            if recent_w is not None and recent_w != w_:
                out.append(pick(f"That's a change: since {first}, {club(w_)} lead the series {hi_}-{lo_}.",
                                f"It wasn't always that way. Going back to {first}, {club(w_)} are {hi_}-{lo_} "
                                f"against {club(b if w_ == a else a)}."))
            else:
                out.append(pick(f"Since {first}, {club(w_)} are {hi_}-{lo_} against {club(b if w_ == a else a)}.",
                                f"Going back to {first}, it's {hi_}-{lo_} {club(w_)}.",
                                f"All-time in the dynasty, {club(w_)} lead {hi_}-{lo_}.",
                                f"{Cap(w_)} have won {hi_} of {hi_ + lo_} meetings since {first}.",
                                f"The all-time series favors {club(w_)}, {hi_}-{lo_}.",
                                f"Since {first}: {club(w_)} {hi_}, {club(b if w_ == a else a)} {lo_}."))
    if post:
        bits = [f"the {y_} {nm} ({club(w_)} in {ww + wl})" if ww + wl > 1 else f"the {y_} {nm} ({club(w_)})"
                for y_, nm, w_, ww, wl in post[:3]]
        bits_ = bits[0] if len(bits) == 1 else ", ".join(bits[:-1]) + " and " + bits[-1]
        if october and len(post) >= 1:
            wins = collections.Counter(p_[2] for p_ in post)
            nth = ords.get(len(post) + 1, f"{len(post) + 1}th")
            if len(post) == 1:
                out.append(pick(f"It's a rematch of {bits_}.", f"They've met once before in October: {bits_}."))
            else:
                lead_ = wins.most_common(1)[0]
                tally = (f"{club(lead_[0])} have won {num(lead_[1])} of them" if lead_[1] * 2 > len(post) else
                         "they've split them")
                out.append(pick(f"It's their {nth} postseason meeting; {tally}. Most recently: {bits_}.",
                                f"This is the {nth} time they've met in October, and {tally}: {bits_}."))
        else:
            lead = ("They also met in " if out else "They met in ") if len(post) == 1 else \
                ("They've also met in the postseason: " if out else "They've met in the postseason: ")
            out.append(lead + bits_ + ("" if len(post) <= 3 else f", and {len(post) - 3} more times") + ".")
    return " ".join(out)


def news_record(news, t):
    for d in news["divisions"]:
        for r in d["rows"]:
            if r["team"] == t:
                return f"{r['w']}-{r['l']}"
    return ""


def photo_of(db, k):
    """The number of his portrait in the game's portrait.big (attrib.dat's column 17: "0123.xsh"), or None"""
    p = db.players.get(k)
    try:
        n = int(p.get(17)) if p else -1
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def write_faces(root, photos, folder):
    """The players' portraits from your game's portrait.big, as small WebP files in folder (kept: only the ones not
    there yet are made). The number of portraits written."""
    import sys
    inst = os.path.join(os.path.dirname(HERE), "installer")
    if inst not in sys.path:
        sys.path.insert(0, inst)
    import potd
    from PIL import Image
    want = [n for n in sorted(photos) if not os.path.isfile(os.path.join(folder, f"{n}.webp"))]
    if not want:
        return 0
    try:
        f = open(os.path.join(root, *potd.PORTRAITS), "rb")
    except OSError:
        return 0
    try:
        import numpy as np
    except ImportError:
        np = None
    os.makedirs(folder, exist_ok=True)
    orders = {}
    made = 0
    with f:
        try:
            ents = potd._big_dir(f)
        except Exception:
            return 0
        for n in want:
            name = "%04d.xsh" % n
            if name not in ents:
                continue
            try:
                off, size = ents[name]
                f.seek(off)
                u = potd._unpack(f.read(size))
                if u[:4] != b"SHPX":
                    continue
                o = struct.unpack_from("<I", u, 20)[0]
                w, h = struct.unpack_from("<HH", u, o + 4)
                if u[o] != 0x7D or w * h * 4 > len(u) - o - 16:
                    continue
                data = u[o + 16:o + 16 + w * h * 4]
                if (w, h) not in orders:
                    orders[(w, h)] = potd._morton(w, h)
                idx = orders[(w, h)]
                if np is not None:  # (swizzled BGRA to RGBA, all at once)
                    a = np.frombuffer(data, np.uint8).reshape(-1, 4)[np.asarray(idx)]
                    img = Image.fromarray(a[:, [2, 1, 0, 3]].reshape(h, w, 4).copy(), "RGBA")
                else:
                    px = bytearray(w * h * 4)
                    for i, j in enumerate(idx):
                        b, g, r, al = data[j * 4:j * 4 + 4]
                        px[i * 4:i * 4 + 4] = bytes((r, g, b, al))
                    img = Image.frombytes("RGBA", (w, h), bytes(px))
                out = os.path.join(folder, f"{n}.webp")
                img.save(out + ".part", "WEBP", quality=80, method=4)
                os.replace(out + ".part", out)
                made += 1
            except Exception:
                continue
    return made


KEEP_EDITIONS = 120  # (each edition is a couple of megabytes)


BOX_FOLDER = ("league news", "box scores")
SNAP_FOLDER = ("league news", "trade snapshots")


def trade_key(tr):
    """a trade's name in the snapshots: its day and everyone in it"""
    return f"{tr['day']}:" + "-".join(str(k) for k in sorted(k for sd in tr["sides"] for k in sd["players"]))


def _lines_of(save, db, keys):
    """{"day", "bat", "pit", "farm_bat", "farm_pit"}: the players' lines this season in a save (big-league and
    minor-league, each {player: {stat: n}}), or None"""
    st = season_stats(save, db)
    if not st or st.get("last_season"):
        return None
    out = dict(day=max((g["day"] for g in save["games"] if g["played"]), default=0), year=st["year"],
               bat={}, pit={}, farm_bat={}, farm_pit={}, farm_at={})
    big = len(db.franchises)
    for k in keys:
        for side in ("bat", "pit"):
            if k in st[side]:
                out[side][str(k)] = dict(st[side][k])
        fb, fp, most = collections.Counter(), collections.Counter(), 0
        for r in save["history"].get(k, []):
            if r["year"] == st["year"] and r["team"] >= big and r["stats"]:
                (fb if r["batter"] else fp).update(r["stats"])
                if sum(r["stats"].values()) > most:  # (where he played most: the game moves the line with him later)
                    most, out["farm_at"][str(k)] = sum(r["stats"].values()), db.team_at(r["team"])
        if fb:
            out["farm_bat"][str(k)] = dict(fb)
        if fp:
            out["farm_pit"][str(k)] = dict(fp)
    return out


def trade_snapshots(root, save, db):
    """Each of this season's trades' players' lines as they were when it was made: {trade_key: snapshot}, kept in
    <game>/league news/trade snapshots/<save folder>.json so every later edition tells a trade's story with the
    numbers of its day. A new trade's: from the backup nearest before it (three days at most), else the save's own
    when the trade's at most two days old; else none (the story uses today's)."""
    import saves05 as S5
    path = os.path.join(root, *SNAP_FOLDER, S5.folder_id(save["name"], save["kind"]) + ".json")
    try:
        with open(path, encoding="utf-8") as f:
            snaps = json.load(f)
    except (OSError, ValueError):
        snaps = {}
    newest = max((g["day"] for g in save["games"] if g["played"]), default=None)
    if newest is None or in_postseason(save):
        return snaps
    year = day(newest).year
    changed = False
    for tr in save["trades"]:
        key = trade_key(tr)
        if key in snaps or tr["day"] > newest_date(save) or day(tr["day"]).year != year:
            continue
        keys = [k for sd in tr["sides"] for k in sd["players"]]
        first = min((g["day"] for g in save["games"]), default=None)
        if first is not None and tr["day"] < first:  # (before the season: its story tells last season)
            snaps[key] = dict(day=tr["day"], year=year, preseason=True, keys=[str(k) for k in keys], bat={}, pit={},
                              farm_bat={}, farm_pit={})
            changed = True
            continue
        near = [(last, f) for last, f in save.get("backups", []) if tr["day"] - 3 <= last <= tr["day"]]
        snap = None
        if near:
            try:
                with open(max(near)[1], "rb") as fh:
                    snap = _lines_of(read_save(fh.read()), db, keys)
            except (OSError, NewsError, struct.error):
                snap = None
        if snap is None and newest - tr["day"] <= 2:
            snap = _lines_of(save, db, keys)
        if snap and snap["year"] == year:
            snaps[key] = snap
            changed = True
    if changed:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".part", "w", encoding="utf-8") as f:
                json.dump(snaps, f)
            os.replace(path + ".part", path)
        except OSError:
            pass
    return snaps


def probable_pitchers(save, boxes, upcoming, hurt=(), ahead=3):
    """Who starts each of a club's next games, from its five-man rotation as the box scores show it: the starters
    of its last games in order, and next the one who started five games ago (or four, six ... back: the first not
    among the last three starters and not hurt), then the one after him. Only when its last five games all have a box
    score (no guessing across a gap). {game_key(g): {club: player}} for each club's next `ahead` games"""
    played = sorted((g for g in save["games"] if g["played"]), key=lambda g: (g["day"], g.get("dh", 1)))
    by_club = collections.defaultdict(list)
    for g in played:
        for t in (g["home"], g["away"]):
            by_club[t].append(g)
    out = collections.defaultdict(dict)
    # a starter the club has since moved to the bullpen (the ledger's position moves; the save still lists him there)
    codes = save.get("pos_codes") or {}
    pen = {m["player"] for m in ((save.get("ledger") or {}).get("position_moves") or [])
           if m["old"] == 0 and m["new"] == 10 and codes.get(m["player"]) == 10}
    hurt = set(hurt) | pen
    for t, gs in by_club.items():
        last = gs[-10:]
        seq = []
        for g in last:
            bx = boxes.get(game_key(g))
            rows = (bx or {}).get("pit", {}).get(t) or []
            seq.append(rows[0][0] if rows else None)
        if len(seq) < 5 or None in seq[-5:]:
            continue
        seq = [k for k in seq if k is not None]
        mine = [g for g in upcoming if t in (g["home"], g["away"])][:ahead]
        for g in mine:
            pick = None
            for back in (5, 4, 6, 3, 7):
                if back <= len(seq):
                    k = seq[-back]
                    if k not in seq[-3:] and k not in hurt:
                        pick = k
                        break
            if pick is None:
                break
            out[game_key(g)][t] = pick
            seq.append(pick)
    return dict(out)


def player_streaks(save, boxes, team_of):
    """Each player's streak going now, from the box scores of his club's games, newest back: a hitting streak (a
    game with an at-bat and no hit ends it; one with no at-bat doesn't count either way) and a pitcher's scoreless
    innings (runs; earned runs when a box from the saves has only those). Told only when the boxes reach back to the
    game that started it (no gap in his club's games), so a streak is never longer than shown. [dict(player, team,
    kind ("hit" or "scoreless"), n (games, or outs), line ((h, ab) for hitters), earned (bool))]"""
    by_club = collections.defaultdict(list)
    for g in sorted((g for g in save["games"] if g["played"]), key=lambda g: (g["day"], g.get("dh", 1))):
        for t in (g["home"], g["away"]):
            by_club[t].append(g)
    out = []
    for k, t in team_of.items():
        gs = by_club.get(t)
        if not gs:
            continue
        hit_n = ab_s = h_s = 0
        hit_done = None  # (None going; True ended by a hitless game: known; False ran into a game with no box)
        sc_outs, sc_done, earned = 0, None, False
        for g in reversed(gs):
            bx = boxes.get(game_key(g))
            if bx is None:
                hit_done = False if hit_done is None else hit_done
                sc_done = False if sc_done is None else sc_done
                break
            if hit_done is None:
                r = next((r for r in bx["bat"].get(t, []) if r[0] == k), None)
                if r and r[1]:
                    if r[3]:
                        hit_n, ab_s, h_s = hit_n + 1, ab_s + r[1], h_s + r[3]
                    else:
                        hit_done = True
            if sc_done is None:
                r = next((r for r in bx["pit"].get(t, []) if r[0] == k), None)
                if r:
                    runs = r[3] if r[3] is not None else r[4]
                    earned = earned or r[3] is None
                    if runs:
                        sc_done = True
                    else:
                        sc_outs += r[1]
            if hit_done is not None and sc_done is not None:
                break
        if hit_done and hit_n >= 10:
            out.append(dict(player=k, team=t, kind="hit", n=hit_n, line=(h_s, ab_s), earned=False))
        if sc_done and sc_outs >= 54:
            out.append(dict(player=k, team=t, kind="scoreless", n=sc_outs, line=None, earned=earned))
    return out


def playoff_odds(save, db, rec, runs, divisions, sims=2000, seed=7):
    """Each club's chances to win its division and to make the postseason (its division or the league's wild card),
    by playing the rest of the schedule out `sims` times: each club as good as its runs scored and allowed say
    (Pythagorean, 1.83), pulled toward .500 by how few games it's played, the home side a little better, ties for a
    spot decided by a coin. {team: (division %, postseason %)}; {} with no games left or none played"""
    import random
    left = [g for g in save["games"] if not g["played"] and g["home"] in rec and g["away"] in rec]
    if not left or not any(sum(v) for v in rec.values()):
        return {}
    strength = {}
    for t, (w, l) in rec.items():
        rs, ra = runs.get(t, (0, 0)) if isinstance(runs.get(t), (list, tuple)) else (0, 0)
        gp = w + l
        p = rs ** 1.83 / (rs ** 1.83 + ra ** 1.83) if rs + ra else 0.5
        strength[t] = (p * gp + 0.5 * 40) / (gp + 40)
    sims = max(400, min(sims, 1_500_000 // len(left)))  # (about a second's work however much is left)
    rnd = random.Random(seed)
    div_of = {r["team"]: i for i, d in enumerate(divisions) for r in d["rows"]}
    won_div, made = collections.Counter(), collections.Counter()
    pairs = [(g["home"], g["away"], strength[g["home"]], strength[g["away"]]) for g in left]
    for _ in range(sims):
        w = {t: rec[t][0] for t in rec}
        for h, a, ph, pa in pairs:
            q = ph * (1 - pa)
            p_home = q / (q + pa * (1 - ph)) if q + pa * (1 - ph) else 0.5
            p_home = min(0.95, p_home + 0.04)
            w[h if rnd.random() < p_home else a] += 1
        for lg in (0, 1):
            leaders = []
            for dv in range(3 * lg, 3 * lg + 3):
                members = [r["team"] for r in divisions[dv]["rows"]]
                top = max(members, key=lambda t: (w[t], rnd.random()))
                leaders.append(top)
                won_div[top] += 1
                made[top] += 1
            rest = [t for t in w if div_of.get(t, -1) // 3 == lg and t not in leaders]
            if rest:
                made[max(rest, key=lambda t: (w[t], rnd.random()))] += 1
    return {t: (100 * won_div[t] / sims, 100 * made[t] / sims) for t in rec}


def magic_numbers(rec, divisions, length):
    """{team: magic number} for each division leader (wins by it plus losses by its nearest rival that clinch the
    division; 0 once clinched) and {team: elimination number} for the rest (the same from the other side; 0 once out)"""
    magic, elim = {}, {}
    for d in divisions:
        rows = d["rows"]
        if len(rows) < 2:
            continue
        top = rows[0]["team"]
        g = length.get(top, 162)
        magic[top] = max(0, max(g + 1 - rec[top][0] - rec[r["team"]][1] for r in rows[1:]))
        for r in rows[1:]:
            elim[r["team"]] = max(0, length.get(r["team"], 162) + 1 - rec[top][0] - rec[r["team"]][1])
    return magic, elim


def series_mvp(sr, boxes, winner):
    """The winners' best player over a whole series, from its box scores (every game's, or none named): a hitter by
    hits, total-ish power and RBI, a pitcher by innings and runs kept off the board. (player, line words) or None"""
    played_ = [g for g in sr["games"] if g["played"]]
    if not played_ or any(game_key(g) not in boxes for g in played_):
        return None
    bat, pit = collections.defaultdict(lambda: [0] * 8), collections.defaultdict(lambda: [0, 0, 0, 0, 0])
    for g in played_:
        bx = boxes[game_key(g)]
        for r in bx["bat"].get(winner, []):
            for i in range(1, 8):
                bat[r[0]][i] += r[i]
        for r in bx["pit"].get(winner, []):
            runs = r[3] if r[3] is not None else r[4]
            p = pit[r[0]]
            p[0] += r[1]
            p[1] += runs
            p[2] += r[6]
            p[3] += 1 if len(r) > 7 and r[7] == "W" else 0
            p[4] += 1 if len(r) > 7 and r[7] == "S" else 0
    cands = []
    for k, b in bat.items():
        ab, runs_, h, rbi, hr = b[1], b[2], b[3], b[4], b[5]
        if ab >= 2 * len(played_):
            cands.append((h * 1.0 + hr * 1.5 + rbi * 0.8 + runs_ * 0.5 - 0.25 * (ab - h), k,
                          f"went {h}-for-{ab}" + ((" with a home run" if hr == 1 else f" with {_num(hr)} home runs")
                                                  if hr else "") +
                          (f" and {rbi} RBI" if rbi else "")))
    for k, p in pit.items():
        outs, runs_, so, w, sv = p
        if outs >= 15 or sv >= 2:
            cands.append((outs / 3 * 0.9 - runs_ * 1.6 + so * 0.2 + w * 1.5 + sv * 1.5, k,
                          (f"won {_num(w)} game{'s' if w != 1 else ''}, " if w else f"saved {_num(sv)}, " if sv else "") +
                          f"allowing {_num(runs_) if runs_ else 'no'} run{'s' if runs_ != 1 else ''} in "
                          f"{outs // 3}{' ' + str(outs % 3) + '/3' if outs % 3 else ''} innings"))
    if not cands:
        return None
    _, k, words = max(cands)
    return k, words


ORD_WORDS = ("", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth",
             "11th", "12th", "13th", "14th", "15th", "16th")


POS_PLACE = {1: "catcher", 2: "first base", 3: "second base", 4: "third base", 5: "shortstop", 6: "left field",
             7: "center field", 8: "right field", 9: "designated hitter"}


def lineup_fill(save, k, t, today, days=10):
    """Who has started in a hurt player's place, from the batting orders of his club's games since he last played
    (the game's box scores have them): the spot he played most in his last games before, and the teammate who's
    started there most since. (player, starts there, games since, "first base"), or None without two such games"""
    boxes = save.get("box") or {}
    games = sorted((g for g in save["games"] if g["played"] and today - days <= g["day"] <= today
                    and t in (g["home"], g["away"])), key=lambda g: (g["day"], g.get("dh", 1)))
    orders = []
    for g in games:
        o = ((boxes.get(game_key(g)) or {}).get("order") or {}).get(t)
        orders.append(dict(o) if o else None)
    played = [i for i, o in enumerate(orders) if o and k in o]
    after = [o for o in orders[(played[-1] + 1 if played else 0):] if o is not None]
    if not played or len(after) < 2 or any(k in o for o in after):
        return None
    spot = collections.Counter(orders[i][k] for i in played).most_common(1)[0][0]
    if spot not in POS_PLACE:
        return None
    who_ = collections.Counter(q for o in after for q, p in o.items() if p == spot)
    if not who_:
        return None
    q, n = who_.most_common(1)[0]
    return q, n, len(after), POS_PLACE[spot]


def _ordinal_word(m, label):
    """ "400th homer", "3,000th hit", "300th win" """
    one = {"home runs": "homer", "hits": "hit", "RBIs": "RBI", "stolen bases": "steal", "wins": "win", "saves": "save",
           "strikeouts": "strikeout"}.get(label, label)
    return f"{m:,}th {one}"


def milestone_game(save, k, t, side, stat, before, mark):
    """The game in which a player reached a career mark, from his club's box scores since the previous edition: his
    career count then (before), and each game's in order until it reaches the mark. (game, opponent), or None when a
    game in between has no box score (no guessing)"""
    boxes = save.get("box") or {}
    since = max((g["day"] for g in (save.get("prev") or {}).get("games", []) if g["played"]), default=None)
    if since is None:
        return None
    games = sorted((g for g in save["games"] if g["played"] and g["day"] > since and t in (g["home"], g["away"])),
                   key=lambda g: (g["day"], g.get("dh", 1)))
    n = before
    for g in games:
        bx = boxes.get(game_key(g))
        if bx is None:
            return None
        if side == "bat":
            r = next((r for r in bx["bat"].get(t, []) if r[0] == k), None)
            i = {"hr": 5, "h": 3, "rbi": 4, "sb": 10}.get(stat)
            if r and i is not None and len(r) <= i:  # (a box from the saves: no steals in it)
                return None
            n += (r[i] if r and i is not None and len(r) > i else 0)
        else:
            r = next((r for r in bx["pit"].get(t, []) if r[0] == k), None)
            if r:
                n += (1 if stat == "w" and len(r) > 7 and r[7] == "W" else 1 if stat == "sv" and len(r) > 7 and
                      r[7] == "S" else r[6] if stat == "so" else 0)
        if n >= mark:
            return g, (g["away"] if g["home"] == t else g["home"])
    return None


def game_key(g):
    """a game's box score key: (day, home, away), and a 2 after them for the second game of a doubleheader (the
    schedule's order: mark_doubleheaders)"""
    return (g["day"], g["home"], g["away"]) + ((2,) if g.get("dh") == 2 else ())


def mark_doubleheaders(save):
    """the second game of the same two clubs on the same day gets dh=2 (once per save; the first keeps none)"""
    seen = set()
    for g in save["games"]:
        k = (g["day"], g["home"], g["away"])
        if k in seen:
            g["dh"] = 2
        else:
            seen.add(k)
            g.pop("dh", None)


POS_NAME = {"C": "catcher", "1B": "first baseman", "2B": "second baseman", "3B": "third baseman", "SS": "shortstop",
            "OF": "outfielder", "DH": "designated hitter"}


def boxes_from_saves(older, newer, db):
    """Box scores for the newest game day's games from two saves of the dynasty a game day apart (the newer one and
    an earlier save or backup whose newest game is the day before's): each player's line for the day is his season
    line in the newer save less the older's, so every hitter's and pitcher's line, simulated games too, as
    read_boxes' boxes {(day, home, away): box}. What the saves don't keep stays out: the batting order (the hitters
    by plate appearances), the pitchers' hits and runs allowed (None; earned runs are kept). A game is kept only when
    its players' lines add up to its line score (runs and hits, both clubs); a club with two games that day, none."""
    if not older or not newer:
        return {}
    played = lambda sv: {g["day"] for g in sv["games"] if g["played"]}
    days = sorted(played(newer) - played(older))
    if len(days) != 1 or (played(older) and max(played(older)) > days[0]):
        return {}
    d = days[0]
    games = [g for g in newer["games"] if g["played"] and g["day"] == d]
    twice = collections.Counter(t for g in games for t in (g["home"], g["away"]))
    year = day(d).year

    def season(sv, k, bat):
        c = collections.Counter()
        for r in sv["history"].get(k, []):
            if r["year"] == year and r["batter"] == bat:
                c.update(r["stats"])
        return c
    club = {}
    for i, keys in newer["rosters"].items():
        if i < len(db.franchises):
            for k in keys:
                club[k] = db.franchises[i]
    lines = collections.defaultdict(lambda: {"bat": [], "pit": []})
    for k in newer["history"]:
        t = club.get(k)
        if t is None or twice[t] != 1:
            continue
        for bat in (True, False):
            x = season(newer, k, bat)
            x.subtract(season(older, k, bat))
            if not any(v > 0 for v in x.values()):
                continue
            if bat:
                pa = x["ab"] + x["bb"] + x["sf"]
                if pa > 0:
                    lines[t]["bat"].append([k, x["ab"], x["r"], x["h"], x["rbi"], x["hr"], x["bb"], x["so"], pa])
            elif x["outs"] > 0 or x["g"] > 0:
                dec = "W" if x["w"] > 0 else "L" if x["l"] > 0 else "S" if x["sv"] > 0 else ""
                lines[t]["pit"].append([k, x["outs"], None, None, x["er"], x["bb"], x["so"], dec])
    out = {}
    for g in games:
        h, a = g["home"], g["away"]
        ok = all(sum(r[2] for r in lines[t]["bat"]) == runs and sum(r[3] for r in lines[t]["bat"]) == hits
                 for t, runs, hits in ((h, g["hr"], g["hh"]), (a, g["ar"], g["ah"])))
        if not ok or not lines[h]["pit"] or not lines[a]["pit"]:
            continue
        bat = {t: [r[:8] for r in sorted(lines[t]["bat"], key=lambda r: -r[8])] for t in (h, a)}
        pit = {t: sorted(lines[t]["pit"], key=lambda r: -r[1]) for t in (h, a)}  # (the starter: the most outs)
        out[(d, h, a)] = dict(day=d, home=h, away=a, bat=bat, pit=pit, source="saves")
    return out


def live_boxes(root, save, db):
    """The box scores the Launcher read from the running game (boxwatch05: league news/box scores/live.json, each
    with both clubs' rosters and line scores, the home club first), matched to this save's games: the clubs by
    their rosters, the game by its line score, and kept only when the hitters' runs add up to it. {(day, home, away):
    box}, the batting order and the pitchers' hits and runs included"""
    path = os.path.join(root, *BOX_FOLDER, "live.json")
    try:
        with open(path, encoding="utf-8") as f:
            seen = json.load(f).get("games", [])
    except (OSError, ValueError):
        return {}
    club = {}
    for i, keys in save["rosters"].items():
        if i < len(db.franchises):
            for k in keys:
                club[k] = db.franchises[i]
    games = {}
    for g in save["games"]:
        if g["played"]:
            games.setdefault((g["home"], g["away"]), []).append(g)
    out = {}
    for b in seen:
        try:
            sides = []
            for roster in b["roster"]:
                votes = collections.Counter(club[k] for k in roster if k in club)
                sides.append(votes.most_common(1)[0][0] if votes else None)
            home, away = sides
            for g in games.get((home, away), []):
                if game_key(g) in out:
                    continue
                hl, al = list(g["hline"]), list(g["aline"])
                if b["line"][0][:len(hl)] == hl[:len(b["line"][0])] and b["line"][1][:len(al)] == al[:len(b["line"][1])] \
                        and sum(r[2] for r in b["bat"][0]) == g["hr"] and sum(r[2] for r in b["bat"][1]) == g["ar"] \
                        and all(r[1] >= 0 for s_ in b["bat"] for r in s_):
                    key_ = game_key(g)
                    out[key_] = dict(day=g["day"], home=home, away=away, **({"dh": 2} if g.get("dh") == 2 else {}),
                                                       bat={home: b["bat"][0], away: b["bat"][1]},
                                                       pit={home: b["pit"][0], away: b["pit"][1]},
                                                       order={home: b["order"][0], away: b["order"][1]},
                                                       source="game")
                    if "err" in b:  # (each fielder's errors: [[player, errors]])
                        out[key_]["err"] = {home: b["err"][0], away: b["err"][1]}
                    if "pen" in b:  # (each pitcher: [player, inning in, inning out, his club's lead when he left])
                        out[key_]["pen"] = {home: b["pen"][0], away: b["pen"][1]}
                    if b.get("moments"):  # (the scoring plays the Launcher saw: boxwatch05.Moments)
                        out[key_]["moments"] = [
                            dict(m_, team=home if m_["side"] == 0 else away) for m_ in b["moments"]]
                    break
        except (KeyError, TypeError, ValueError, IndexError):
            continue
    return out


def gather_boxes(root, save, db):
    """Every box score for this dynasty: the recorded ones (read_boxes), and the newest game day's from the save
    against the one before it: the game's backup from before the newest game (save["prev"]) or League News' own
    snapshot of the last save it read (league news/box scores/<folder>-last.json: this season's lines and game
    days); the new ones are added to the recorded file, so box scores pile up a game day at a time, and the snapshot
    is replaced with this save's. Nothing breaks when the files can't be read or written."""
    import saves05 as S5
    mark_doubleheaders(save)
    folder = os.path.join(root, *BOX_FOLDER)
    sid = S5.folder_id(save["name"], save["kind"])
    snap_path = os.path.join(folder, sid + "-last.json")
    snap = None
    try:
        with open(snap_path, encoding="utf-8") as f:
            raw = json.load(f)
        snap = dict(games=[dict(day=d_, played=True) for d_ in raw["days"]],
                    history={int(k): [dict(year=r[0], batter=bool(r[1]), stats=r[2]) for r in rows]
                             for k, rows in raw["history"].items()})
    except (OSError, ValueError, KeyError, TypeError):
        pass
    new = {}
    if snap and any(k_ in raw for k_ in ("scores",)) and not same_run(dict(games=raw["scores"]), save):
        snap = None  # (the last save read was from another run of the dynasty)
    for older in (save.get("prev"), snap):
        new.update(boxes_from_saves(older, save, db))
    new.update(live_boxes(root, save, db))  # (the game's, from its memory: the batting order and more)
    have = read_boxes(root, save)
    # (each box has to add up to its game's score in this save: a game replayed from an older save, or a box from
    # a save that's since been loaded over, never shows; the file keeps it, for the save it does belong to)
    score = {game_key(g): (g["hr"], g["ar"]) for g in save["games"] if g["played"]}

    def fits(key, b):
        try:
            runs_ = tuple(sum(r[2] for r in b["bat"].get(t, [])) for t in key[1:3])
        except (TypeError, IndexError):
            return False
        return score.get(key) == runs_
    boxes, stored = {}, dict(have)
    for key in set(new) | set(have):
        ok = [b for b in (new.get(key), have.get(key)) if b and fits(key, b)]
        if ok:
            best = next((b for b in ok if b.get("source") == "game"), ok[0])  # (the game's first: it has more)
            boxes[key] = best
            stored[key] = best
        elif key in new and key not in have:
            pass  # (a new box that doesn't add up: left out)
    try:
        os.makedirs(folder, exist_ok=True)
        if any(stored.get(k_) is not have.get(k_) for k_ in stored):  # (the file keeps every box found, newest first)
            games = sorted(stored.values(), key=lambda b: -b["day"])
            with open(os.path.join(folder, sid + ".json"), "w", encoding="utf-8") as f:
                json.dump({"games": [dict(b, bat={str(t): r for t, r in b["bat"].items()},
                                          pit={str(t): r for t, r in b["pit"].items()}) for b in games]}, f)
        played = sorted({g["day"] for g in save["games"] if g["played"]})
        if played:
            year = day(played[-1]).year
            hist = {str(k): [[r["year"], int(r["batter"]), r["stats"]] for r in rows if r["year"] == year]
                    for k, rows in save["history"].items()}
            with open(snap_path, "w", encoding="utf-8") as f:
                json.dump({"days": played, "history": {k: v for k, v in hist.items() if v},
                           "scores": [{q: g[q] for q in ("day", "home", "away", "played", "hr", "ar")}
                                      for g in save["games"] if g["played"]]}, f)
    except (OSError, TypeError, ValueError):
        pass
    return boxes


def read_boxes(root, save):
    """The box scores recorded for this dynasty, {(day, home, away): box}: <game>/league news/box scores/<the save's
    folder>.json, {"games": [box]}. A box: dict(day, home, away (the schedule's numbers), bat {team: [[player, AB, R, H,
    RBI, HR, BB, SO]]}, pit {team: [[player, outs, H, R, ER, BB, SO, decision ("W", "L", "S" or "")]]}), each list in
    the order they played (the starting pitcher first). The save has no box scores: they come from the game's memory
    while it plays (FORMAT_NOTES 3.12); no file, none."""
    import saves05 as S5
    path = os.path.join(root, *BOX_FOLDER, S5.folder_id(save["name"], save["kind"]) + ".json")
    try:
        with open(path, encoding="utf-8") as f:
            games = json.load(f).get("games", [])
    except (OSError, ValueError):
        return {}
    out = {}
    for b in games:
        try:
            key = (int(b["day"]), int(b["home"]), int(b["away"])) + ((2,) if b.get("dh") == 2 else ())
            b["bat"] = {int(t): rows for t, rows in b.get("bat", {}).items()}
            b["pit"] = {int(t): rows for t, rows in b.get("pit", {}).items()}
            for f_ in ("err", "pen"):
                if f_ in b:
                    b[f_] = {int(t): rows for t, rows in b[f_].items()}
        except (KeyError, TypeError, ValueError):
            continue
        out[key] = b
    return out


def _colleges(root, save):
    """{player: (first, last, college, year, winter)} drafted out of a draft class from MVP 06 (draft05.py)"""
    try:
        import draft05
        import saves05
        return draft05.colleges(root, saves05.folder_id(save["name"], save["kind"]))
    except Exception:  # (never a reason for the news to fail)
        return {}


def publish(root, data, base):
    """This save's League News as an edition kept by its newest game day: <base>/<save name>/<date>.html, with
    editions.js (the list every edition reads for its Back issues menu, newest first) and <base>/<save name>.html
    sending to the newest. The path of the edition written."""
    import json
    save = with_backups(root, read_save(data))
    db = Database(root)
    db.bind(save)
    save["box"] = gather_boxes(root, save, db)
    save["snapshots"] = trade_snapshots(root, save, db)
    save["ledger"] = update_ledger(root, save, db)
    save["colleges"] = _colleges(root, save)
    news = build(save, db)
    record_honors(save, news)
    news["from_backups"] = save["from_backups"]
    news["faces_url"] = "../faces/"  # (league news/faces: the portraits, shared by every save's editions)
    page = render(news)
    write_faces(root, news.get("photos", ()), os.path.join(base, "faces"))
    name = "".join(c if c.isalnum() or c in " -_" else "_" for c in save["name"]).strip() or "save"
    when = news["today"] or news["next_day"]
    stem = when.isoformat() if when else "preseason"
    if news["postseason"] and when:
        stem += "-postseason"
    folder = os.path.join(base, name)
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, stem + ".html")
    with open(out + ".part", "w", encoding="utf-8") as f:
        f.write(page)
    os.replace(out + ".part", out)
    pat = re.compile(r"^(\d{4})-(\d\d)-(\d\d)(-postseason)?\.html$|^preseason\.html$")
    have = sorted((n for n in os.listdir(folder) if pat.match(n)), reverse=True)
    for old in have[KEEP_EDITIONS:]:
        try:
            os.remove(os.path.join(folder, old))
        except OSError:
            pass
    have = have[:KEEP_EDITIONS]
    def label(n):
        m = pat.match(n)
        if not m or not m.group(1):
            return "Before the season"
        d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return f"{d.strftime('%a')} {d.month}/{d.day}/{d.year}" + (" (postseason)" if m.group(4) else "")
    # newest first: by date (the preseason page before every dated one)
    have.sort(key=lambda n: (n != "preseason.html", n), reverse=True)
    with open(os.path.join(folder, "editions.js"), "w", encoding="utf-8") as f:
        f.write("var EDITIONS=" + json.dumps([[n, label(n)] for n in have]) + ";\n")
    with open(os.path.join(base, name + ".html"), "w", encoding="utf-8") as f:
        href = html.escape(f"{name}/{have[0]}", quote=True).replace(" ", "%20")
        f.write(f"<!doctype html><meta charset=utf-8><title>{html.escape(name)}: League News</title>"
                f"<meta http-equiv=refresh content='0; url={href}'><a href='{href}'>The newest League News</a>")
    return out


def make(root, data):
    """The page for a save (data.dat's bytes), with the game installed at root: HTML text. Its transactions reach
    back through the game's backups of it (with_backups)."""
    save = with_backups(root, read_save(data))
    db = Database(root)
    db.bind(save)
    save["box"] = gather_boxes(root, save, db)
    save["snapshots"] = trade_snapshots(root, save, db)
    save["ledger"] = update_ledger(root, save, db)
    save["colleges"] = _colleges(root, save)
    news = build(save, db)
    record_honors(save, news)
    news["from_backups"] = save["from_backups"]
    return render(news)
