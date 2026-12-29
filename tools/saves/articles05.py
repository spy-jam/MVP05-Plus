"""League News articles: the longer stories behind the headlines, each on its own page (#art-<n>), written from the
save the way a baseball site's writers would put them together: trade stories with grades, signings and call-ups,
the trade deadline's winners and losers, its deals ranked and its superlatives, who gets a bigger role after it,
game stories, every walk-off of a club's season, report cards, the free agent big board, each club's offseason
preview, and in the spring every club's offseason graded and the scouts' reports on who changed over the winter.

Everything is the save's own numbers put into sentences: each kind of article has several ways of saying each part,
picked by the story (the same article reads the same in every issue). An article is dict(id, kind, head, dek, day,
teams, players, blocks); a block is ("p", text), ("h", text), ("ul", [text]), ("ol", [(title, text)]),
("h3", text), ("table", head, rows), ("line", game) (a line score) or ("note", text). The text is plain: the page links the
players' and clubs' names (news05.render).

The save has no box scores (who homered, who pitched): a game story is told from the line score, the hits and
errors, the streaks, the series and the standings, with what each club's best players have done this season beside
it, never as what they did in that game."""
import bisect
import collections
import datetime
import re
import zlib

import news05 as N

GRADES = ((0.30, "A"), (0.18, "A-"), (0.08, "B+"), (-0.04, "B"), (-0.12, "B-"), (-0.20, "C+"), (-0.30, "C"),
          (-0.45, "C-"), (-9, "D"))
REPORT_GRADES = ((150, "A+"), (135, "A"), (125, "A-"), (115, "B+"), (106, "B"), (99, "B-"), (92, "C+"), (84, "C"),
                 (76, "C-"), (66, "D"), (0, "F"))
ROLE_WORDS = {"C": "catcher", "1B": "first baseman", "2B": "second baseman", "3B": "third baseman",
              "SS": "shortstop", "LF": "left fielder", "CF": "center fielder", "RF": "right fielder"}
POS_WORD = dict(ROLE_WORDS, OF="outfielder", DH="designated hitter")
NEED_WORDS = {"C": "catcher", "1B": "first base", "2B": "second base", "3B": "third base", "SS": "shortstop",
              "LF": "left field", "CF": "center field", "RF": "right field", "SP": "the rotation",
              "LSP": "a lefty for the rotation", "CL": "closer", "RP": "the bullpen", "LRP": "a lefty in the bullpen"}
# a game story's dateline: the home club's city, where its name is a state's or a region's
DATELINES = {"Florida": "MIAMI", "Texas": "ARLINGTON", "Arizona": "PHOENIX", "Colorado": "DENVER",
             "Minnesota": "MINNEAPOLIS", "Tampa Bay": "ST. PETERSBURG", "Anaheim": "ANAHEIM", "Montreal": "MONTREAL",
             "Washington": "WASHINGTON", "Oakland": "OAKLAND", "Golden State": "SAN FRANCISCO",
             "New England": "BOSTON", "Carolina": "CHARLOTTE"}
INNING_WORDS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")


def pick(seed, *options):
    """One of the options, the same one for the same seed every time"""
    return options[zlib.crc32(str(seed).encode()) % len(options)]


def pick_new(seed, used, *options):
    """pick, but one not in `used` (the sentences an article has said) while there is one; adds it to `used`"""
    if used is None:
        return pick(seed, *options)
    n = zlib.crc32(str(seed).encode()) % len(options)
    out = next((options[(n + i) % len(options)] for i in range(len(options))
                if options[(n + i) % len(options)] not in used), options[n])
    used.add(out)
    return out


def cap(x):
    return x[:1].upper() + x[1:]


def listed(words):
    words = [w for w in words if w]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else ""


def apart(needs):
    """Needs that aren't each other: no "the bullpen and a lefty in the bullpen" """
    return [r for r in needs if not (r == "LRP" and "RP" in needs) and not (r == "LSP" and "SP" in needs)]


def inning(i):
    """1 -> "first", 12 -> "12th" """
    return INNING_WORDS[i - 1] if 1 <= i <= 9 else N._ord(i)


def his_(he):
    """ "his", or "<name>'s" when the sentence names him """
    return "his" if he == "He" else f"{he}'" if he.endswith("s") else f"{he}'s"  # (one style: "Giles'")


def fa_words(seed, after=""):
    """ "can become a free agent" / "will be eligible for free agency", the same for the same seed"""
    return pick(f"{seed}fa", f"can become a free agent{after}", f"will be eligible for free agency{after}", f"can hit the open market{after}", f"can test free agency{after}",
                f"will be free to sign anywhere{after}", f"can leave as a free agent{after}")


def an(n):
    """ "an" before a number said with a vowel sound (8, 11, 18, 80-89, 8.00, eight, eleven ...); "a" before the rest"""
    t = str(n).lstrip("+")
    if t[:1].isalpha():
        if t.startswith(("RBI", "ERA", "MVP", "NL ", "AL ", "SS", "LF", "RF", "LHP", "RHP")):  # (said letter by letter)
            return "an"
        if t.lower().startswith(("one", "once", "uni", "use", "usu", "eu")):  # (said with a "w" or "y": a one-year deal)
            return "a"
        return "an" if t[0].lower() in "aeio" else "a"
    lead = t.split(".")[0].split("-")[0]
    return "an" if lead.startswith("8") or lead in ("11", "18") or (len(lead) in (5, 6) and lead[:2] in ("11", "18")) \
        else "a"


def runs_word(n):
    return "a run" if n == 1 else f"{N._num(n)} runs"


class Ctx:
    """What the articles need from the save and the page, and the ways of saying things about it."""

    def turn(self, site, seed, *options):
        """pick, but across the whole page: the way of saying it used least so far here, so thirty trade stories don't
        all say the same few things (ties go the way the seed points)"""
        used = self.__dict__.setdefault("_turns", {}).setdefault(site, collections.Counter())
        i = min(range(len(options)), key=lambda j: (used[j], zlib.crc32(f"{seed}|{j}".encode())))
        used[i] += 1
        return options[i]

    def __init__(self, save, c):
        self.save, self.c = save, c
        self.db = db = c["db"]
        self.names = save["names"]
        self.stats = c["stats"] or {"bat": {}, "pit": {}, "games": {}, "year": None}
        self.rec = c["rec"]
        self.leader_gb, self.wildcard = c["leader_gb"], c["wildcard"]
        self.today = c["today"]
        self.year = (self.stats.get("year") if self.stats.get("year") else N.day(self.today).year if self.today
                     else 2005)
        self.contracts = save.get("contracts", {})
        # (the season the save's contracts count from: the schedule's; in the spring the stats are still last season's)
        self.sched_year = N.day(min(g["day"] for g in save["games"])).year if save["games"] else self.year
        self.cn = N.club_needs(save, db, self.stats)
        self.left = collections.Counter()
        for g in save["games"]:
            if not g["played"]:
                self.left[g["home"]] += 1
                self.left[g["away"]] += 1
        shared = collections.Counter(db.city(t) for t in db.franchises)
        self.shared = shared
        # the postseason: the standings are the playoffs' records, so a club's season is "made it" or "missed it"
        self.post = c["postseason"]
        self.playoff = c.get("playoff_clubs") or set()
        self.final = bool(self.stats.get("final"))
        # the standings as of a day (a trade's, the deadline's): set by as_of(); None, today's
        self.at = None
        self._at_cache = {}
        self.guess = {}
        self.trade_art = {}  # (a trade's story: {id(trade): article id})
        self.norms = c.get("norms") or {}
        self.frozen = None  # (a trade's snapshot while its story is written: the lines of its day)
        self.trade_day = None  # (the day of the trade whose story is being written)

    # ---- names
    def org(self, t):
        return self.db.org_of.get(t, t)

    def full(self, t):
        return self.db.full(self.org(t))

    def club(self, t):
        return self.db.club(self.org(t))

    def city(self, t):
        """the city, or "the White Sox" where two clubs share one (in a sentence, after a verb)"""
        t = self.org(t)
        x = self.db.city(t)
        return x if self.shared[x] == 1 else f"the {self.db.club(t)}"

    def poss(self, t):
        """ "the Mariners'", "the Red Sox's" -> "the Red Sox'", "Minnesota's" for a club name without an s """
        c = self.club(t)
        return f"the {c}'" if c.endswith(("s", "Sox")) else f"the {c}'s"

    def name(self, k):
        return self.names.get(k) or self.db.name(k) or "an unnamed player"

    def last(self, k):
        return N.surname(self.name(k))

    def who(self, k):
        p = self.db.pos(k)
        return f"{p} {self.name(k)}" if p else self.name(k)

    def age(self, k):
        return self.db.age(k, N.day(self.today) if self.today else datetime.date(self.year, 7, 1))

    # ---- the player
    def lines(self, k):
        if self.frozen is not None:
            f = self.frozen
            if f.get("preseason") and str(k) in f.get("keys", ()):
                return None, None  # (traded before this season: last season's line tells it)
            if str(k) in f["bat"] or str(k) in f["pit"] or str(k) in f["farm_bat"] or str(k) in f["farm_pit"]:
                mk = lambda d: self._counter(d, k)
                return mk(f["bat"].get(str(k))), mk(f["pit"].get(str(k)))
        return self.stats["bat"].get(k), self.stats["pit"].get(k)

    def _counter(self, d, k):
        """a snapshot's line as a season line (a Counter with his club then)"""
        if not d:
            return None
        c = collections.Counter(d)
        live = self.stats["bat"].get(k) or self.stats["pit"].get(k)
        c.team = getattr(live, "team", None)
        return c

    def club_of(self, k):
        """the club whose roster he's on now (its big-league club for a farm team's), or None"""
        if "_club_of" not in self.__dict__:
            self._club_of = {q: self.org(self.db.franchises[i]) if i < len(self.db.franchises) else None
                             for i, ks in self.save["rosters"].items() for q in ks}
            for i, ks in self.save["rosters"].items():  # (a farm team's: its parent club)
                if i >= len(self.db.franchises):
                    for q in ks:
                        self._club_of.setdefault(q, None)
        return self._club_of.get(k)

    def freeze(self, snap):
        """tell stories with a trade's snapshot (None: today's numbers again)"""
        self.frozen = snap
        self.__dict__.pop("_career", None)

    def role(self, k):
        """(role, hand, closer)"""
        bat, pit = self.lines(k)
        role, hand = N.player_role(self.db, k, pit)
        closer = role == "RP" and bool(pit) and pit.get("sv", 0) >= 5
        return role, hand, closer

    def is_pitcher(self, k):
        role = self.role(k)[0]
        return role in ("SP", "RP") or self.db.pos(k) in ("RHP", "LHP")

    def describe(self, k):
        """ "right-handed starter", "closer", "shortstop" """
        role, hand, closer = self.role(k)
        if closer:
            return "closer"
        if role in ("SP", "RP"):
            return f"{'left' if hand == 'L' else 'right'}-handed {'starter' if role == 'SP' else 'reliever'}"
        if role:
            return ROLE_WORDS.get(role, "infielder")
        return {"OF": "outfielder", "DH": "designated hitter"}.get(self.db.pos(k), "infielder")

    def value(self, k):
        bat, pit = self.lines(k)
        return N.player_value(self.db, k, bat, pit)

    def fmt(self, k, bat, pit):
        """ ".285 with 12 HR and 40 RBI", "8-5 with a 3.45 ERA in 98 innings", "21 saves and a 2.80 ERA", or "" """
        if self.is_pitcher(k) and pit and pit.get("outs"):
            era = 27 * pit["er"] / pit["outs"]
            inn_ = ip(pit["outs"])  # ("4 1/3")
            if pit.get("sv", 0) >= 5:
                return f"{pit['sv']} saves and {an(f'{era:.2f}')} {era:.2f} ERA"
            if (pit.get("gs", 0) or pit["outs"] >= 12 * max(pit.get("g", 1), 1)) and not pit.get("w") and \
                    not pit.get("l"):  # (no decision yet: "0-0" reads oddly)
                return f"{an(f'{era:.2f}')} {era:.2f} ERA in {inn_} inning{'s' if pit['outs'] != 3 else ''}"
            if pit.get("gs", 0) or pit["outs"] >= 12 * max(pit.get("g", 1), 1):
                return f"{pit['w']}-{pit['l']} with {an(f'{era:.2f}')} {era:.2f} ERA in {inn_} inning{'s' if pit['outs'] != 3 else ''}"
            return f"{an(f'{era:.2f}')} {era:.2f} ERA in {pit.get('g', 0)} game{'s' if pit.get('g', 0) != 1 else ''}"
        if bat and bat.get("ab"):
            hr_, rbi_ = bat["hr"], bat["rbi"]
            if not hr_ and not rbi_:
                return f"{N.rate3(bat['h'] / bat['ab'])} with no homers or RBI"
            return (f"{N.rate3(bat['h'] / bat['ab'])} with " + ("no homers" if not hr_ else f"{hr_} HR") +
                    f" and {rbi_} RBI")
        return ""

    def line(self, k, suffix=True):
        """This season's line ("hitting .285 with 12 HR and 40 RBI" ...), else this season's in the minors ("... at
        Omaha (AAA)"), else his last season's ("... in 2006"), or "" """
        bat, pit = self.lines(k)
        x = self.fmt(k, bat if bat and bat.get("ab", 0) >= 15 else None, pit if pit and pit.get("outs", 0) >= 15
                     else None)
        if x:
            return x + (" this season" if self.final and suffix else "")
        rows = [r for r in self.save["history"].get(k, []) if r["stats"] and r["year"] <= self.year]
        farm = [r for r in rows if r["year"] == self.year and r["team"] >= len(self.db.franchises)]
        if self.frozen is not None and self.frozen.get("preseason"):
            farm = []  # (traded before the season: nothing this year yet)
        if self.frozen is not None and farm:  # (the minors as of the trade's day: its snapshot's totals)
            fb, fp = self.frozen["farm_bat"].get(str(k)), self.frozen["farm_pit"].get(str(k))
            if fb or fp:
                x = self.fmt(k, collections.Counter(fb or {}), collections.Counter(fp or {}))
                if x:
                    t = (self.frozen.get("farm_at") or {}).get(str(k))
                    return x + (f" at {self.db.farm(t)}" if t else " in the minors")
        if farm:
            b, p = collections.Counter(), collections.Counter()
            for r in farm:
                (b if r["batter"] else p).update(r["stats"])
            x = self.fmt(k, b, p)
            if x:
                t = self.db.team_at(max(farm, key=lambda r: sum(r["stats"].values()))["team"])
                return x + (f" at {self.db.farm(t)}" if t else " in the minors")
        past = [r for r in rows if r["year"] < self.year]
        if not past:
            return ""
        y = max(r["year"] for r in past)
        b, p = collections.Counter(), collections.Counter()
        for r in past:
            if r["year"] == y:
                (b if r["batter"] else p).update(r["stats"])
        x = self.fmt(k, b, p)
        return x + f" in {y}" if x else ""

    def short_line(self, k):
        """ ".285, 12 HR, 40 RBI" / "8-5, 3.45 ERA" / "21 SV, 2.80 ERA"; "" for a handful of at-bats or innings"""
        bat, pit = self.lines(k)
        bat = bat if bat and bat.get("ab", 0) >= 15 else None
        pit = pit if pit and pit.get("outs", 0) >= 15 else None
        if self.is_pitcher(k) and pit and pit.get("outs"):
            era = 27 * pit["er"] / pit["outs"]
            return (f"{pit['sv']} SV, {era:.2f} ERA" if pit.get("sv", 0) >= 5 else
                    f"{pit['w']}-{pit['l']}, {era:.2f} ERA" if pit.get("w", 0) + pit.get("l", 0) else
                    f"{era:.2f} ERA in {ip(pit['outs'])} IP")
        if bat and bat.get("ab"):
            return f"{N.rate3(bat['h'] / bat['ab'])}, {bat['hr']} HR, {bat['rbi']} RBI"
        return ""

    def in_majors(self, k):
        """a big-leaguer: on a big-league roster now, or with a big-league line this season"""
        bat, pit = self.lines(k)
        return bool((bat and bat.get("ab")) or (pit and pit.get("outs"))) or any(
            k in ks for i, ks in self.save["rosters"].items() if i < len(self.db.franchises))

    def tenure(self, k, before=None):
        """(club, seasons, whole): the big-league club he played for most recently (in a season before `before`, when
        given), how many of his big-league seasons were with it, and whether that's all of them; None without one"""
        big = len(self.db.franchises)
        rows = [(r["year"], self.org(self.db.team_at(r["team"]))) for r in self.save["history"].get(k, [])
                if r["team"] < big and (before is None or r["year"] < before)]
        if not rows:
            return None
        club = max(rows)[1]
        last_ = {c for y, c in rows if y == max(rows)[0]}
        if len(last_) > 1:  # (traded during it: the history doesn't say which came last, his last trade does)
            for t_ in sorted(((self.save.get("ledger") or {}).get("trades") or []) + self.save.get("trades", []),
                             key=lambda z: z["day"]):
                if N.day(t_["day"]).year == max(rows)[0] and len(t_["sides"]) == 2:
                    for sd, other in (t_["sides"], t_["sides"][::-1]):
                        if k in sd["players"] and self.org(other["team"]) in last_:
                            club = self.org(other["team"])
        years = {y for y, _ in rows}
        with_ = {y for y, c in rows if c == club}
        return club, len(with_), with_ == years

    def leaving_line(self, k, new, seed, before=None):
        """a sentence for a player leaving a club he spent years with (five seasons or more, most of his career) for
        another one ("He leaves the Royals after 13 seasons, his whole career."); "" otherwise"""
        tn = self.tenure(k, before)
        if not tn or tn[0] == new or tn[1] < 5:
            return ""
        club, n, whole = tn
        years = {r["year"] for r in self.save["history"].get(k, []) if r["team"] < len(self.db.franchises)}
        if not whole and n < 0.7 * len(years):
            return ""
        c = self.club(club)
        n_ = N._num(n) if n < 10 else str(n)
        if whole:
            return pick(seed + "lv", f"He leaves the {c} after {n_} seasons, his whole big-league career.",
                        f"It ends a {n}-year run with the {c}, the only big-league club he'd ever played for.",
                        f"For the first time in his career, he won't be {an(c)} {c[:-1]}." if c.endswith("s") else
                        f"For the first time in his career, he won't be with the {c}.",
                        f"He'd spent all {n_} of his big-league seasons with the {c}.",
                        f"The {c} were his only big-league home for {n_} seasons. Not anymore.",
                        f"After {n_} seasons, all of them with the {c}, he's moving on.")
        return pick(seed + "lv", f"He leaves the {c} after {n_} seasons.",
                    f"It ends a {n}-year run with the {c}.", f"He'd spent {n_} seasons with the {c}.",
                    f"After {n_} seasons with the {c}, he's moving on.",
                    f"The {c} had been home for {n_} seasons.", f"It's the end of {n_} seasons with the {c}.")

    def career(self, k):
        """How this season compares with his big-league career before it: dict(kind ("best", "career year", "down",
        "bounce", "worst", "norm" or None), pitcher, now, before (his career rate before this season), last (last
        season's), last_year, seasons (counted)), or None when there isn't enough of either. Pitchers by ERA; hitters
        by average plus home runs (H + 1.5 HR per at-bat: the seasons before a dynasty keep only AB, H, HR and RBI, no
        walks or total bases); a season counts with 100 at-bats or 50 innings."""
        if k in self.__dict__.setdefault("_career", {}):
            return self._career[k]
        pit = self.is_pitcher(k)
        bat, pst = self.lines(k)
        now_s = pst if pit else bat
        out = None
        big = len(self.db.franchises)
        years = collections.defaultdict(collections.Counter)
        for r in self.save["history"].get(k, []):
            if r["year"] < self.year and r["team"] < big and r["batter"] != pit and r["stats"]:
                years[r["year"]].update(r["stats"])
        tot = collections.Counter()
        for st in years.values():
            tot.update(st)
        rate = (lambda st: 27 * st["er"] / st["outs"] if st.get("outs") else None) if pit else \
            (lambda st: (st["h"] + 1.5 * st["hr"]) / st["ab"] if st.get("ab") else None)
        # (a reliever's seasons are short: 20 innings is a full one, and his career counts from 50 innings)
        pen = pit and now_s and now_s.get("g") and now_s.get("outs", 0) / now_s["g"] < 6
        enough = (lambda st: st.get("outs", 0) >= (60 if pen else 150)) if pit else (lambda st: st.get("ab", 0) >= 100)
        if now_s and (now_s.get("outs", 0) >= (36 if pen else 45) if pit else now_s.get("ab", 0) >= 60) and \
                (tot.get("outs", 0) >= (150 if pen else 240) if pit else tot.get("ab", 0) >= 300):
            now, before = rate(now_s), rate(tot)
            full = {y: rate(st) for y, st in years.items() if enough(st)}
            last_year = max(years) if years else None
            last = rate(years[last_year]) if last_year and enough(years[last_year]) else None
            better = (lambda a, b: a < b) if pit else (lambda a, b: a > b)  # (a better than b)
            gap = (before - now) if pit else (now - before)  # (> 0: better than his career)
            big_gap, small = ((1.00, 0.50) if pen else (0.80, 0.35)) if pit else (0.040, 0.015)
            kind = None
            # (a best or worst season needs a few full ones to beat and most of a season's sample of its own: a hot
            # or cold month against three full seasons says "career year" or "off year", not "best" or "worst")
            solid = now_s.get("outs", 0) >= (90 if pen else 120) if pit else now_s.get("ab", 0) >= 200
            if len(full) >= 3 and solid and all(better(now, v) for v in full.values()) and gap > small:
                kind = "best"
            elif gap >= big_gap:
                kind = "career year"
            elif len(full) >= 3 and solid and all(better(v, now) for v in full.values()) and -gap > small:
                kind = "worst"
            elif -gap >= (1.0 if pit else big_gap):
                kind = "down"
            elif last is not None and ((last - before) if pit else (before - last)) >= big_gap and abs(gap) <= small:
                kind = "bounce"
            elif abs(gap) <= small:
                kind = "norm"
            elif gap > 0:  # (between his norm and a career year, either way)
                kind = "up"
            else:
                kind = "dip"
            # (last season was a rough one: a good season now is a turnaround, said with it)
            rough = last is not None and last_year == self.year - 1 and \
                ((last - before) if pit else (before - last)) >= big_gap
            out = dict(kind=kind, pitcher=pit, now=now, before=before, last=last, last_year=last_year, rough=rough,
                       seasons=len(years), avg=tot["h"] / tot["ab"] if not pit and tot.get("ab") else None)
        self._career[k] = out
        return out

    SHORT_NOTES = {"best": ("the best season of his career", "a career best", "his best year yet", "his finest year"),
                   "career year": ("a career year", "well above his career norms", "a big step up from his usual"),
                   "worst": ("the worst season of his career", "a career-worst year", "his worst year yet",
                             "a year to forget"),
                   "down": ("an off year by his standards", "a down year for him", "below his usual standard"),
                   "up": ("a bit better than his usual", "a step up from his norm", "a little ahead of his career pace"),
                   "dip": ("a little below his usual", "a slight dip for him", "a bit off his norm"),
                   "norm": ("right in line with his track record", "about what he always does",
                            "a typical year for him", "much like his usual year")}

    def career_note(self, k, seed="", short=False, used=None):
        """A sentence on how his season compares with his career ("It's the best season of his career.", "That's
        well off his career .820 OPS."), or a clause for a list (short: "a career year"); "" when nothing to say"""
        c = self.career(k)
        if not c or not c["kind"]:
            return ""
        kind, pit = c["kind"], c["pitcher"]
        norm = f"{c['before']:.2f} ERA" if pit else f"{N.rate3(c['before'])} OPS"
        if short:  # (used: the notes said already in this list, so the same words don't repeat)
            if kind in ("best", "career year") and c.get("rough") and self.deal_began(k, c["last_year"]):
                b_ = self.deal_began(k, c["last_year"])
                opts = (f"a turnaround after a rough first year of {b_}", f"a big rebound from a rough first year of {b_}")
            elif kind in ("best", "career year") and c.get("rough"):
                opts = (f"a turnaround after a rough {c['last_year']}", f"a big rebound from a rough {c['last_year']}",
                        f"a strong answer to a rough {c['last_year']}")
            elif kind == "bounce":
                opts = (f"a bounce-back year after a rough {c['last_year']}", f"back on track after a rough {c['last_year']}",
                        f"a rebound from a poor {c['last_year']}")
            else:
                opts = self.SHORT_NOTES[kind]
            if used is None:
                return opts[0]
            i = zlib.crc32(f"{seed}{k}".encode()) % len(opts)
            o = next((opts[(i + j) % len(opts)] for j in range(len(opts)) if opts[(i + j) % len(opts)] not in used),
                     opts[i])
            used.add(o)
            return o
        sd = f"{seed}{k}c"

        def pk(sd_, *opts):  # (a full sentence: one the article hasn't used yet, when `used` is given)
            if used is None:
                return pick(sd_, *opts)
            n_ = zlib.crc32(str(sd_).encode()) % len(opts)
            o = next((opts[(n_ + j_) % len(opts)] for j_ in range(len(opts)) if opts[(n_ + j_) % len(opts)] not in used),
                     opts[n_])
            used.add(o)
            return o
        if pit:
            came, his = f"he came in with a career {c['before']:.2f} ERA", f"his career {c['before']:.2f} ERA"
        else:
            avg = N.rate3(c["avg"])
            came, his = f"he came in a career {avg} hitter", f"his career {avg} average"
        if kind in ("best", "career year") and c.get("rough"):  # (a turnaround: a rough last season, a big one now)
            ly = c["last_year"]
            began = self.deal_began(k, ly)
            if began:  # (the rough year was a new deal's first)
                last_ = f"{c['last']:.2f} ERA" if pit else f"{N.rate3(c['last'])} average"
                return pk(sd, f"It's quite a turnaround from a rough first year of {began} in {ly}"
                                + (f" ({last_})." if pit else "."),
                            f"After a rough first year of {began}, he's having " +
                            ("the best season of his career." if kind == "best" else "a career year."),
                            f"The first year of {began} was a rough one ({last_} in {ly}); this one has been anything but.",
                            f"Year one of {began} didn't go well ({last_} in {ly}). This season is a different story.",
                            f"Whatever went wrong in the first year of {began} has been fixed.",
                            f"The {ly} struggles after {began} are behind him.")
            last_ = f"{c['last']:.2f} ERA" if pit else f"{N.rate3(c['last'])} average"
            return pk(sd, f"It's quite a turnaround from a rough {ly}" + (f" ({last_})." if pit else "."),
                        f"After a rough {ly}, he's having " + ("the best season of his career." if kind == "best" else
                                                              "a career year."),
                        f"He's put a rough {ly} well behind him" + (f": that {last_} is a memory." if pit else "."),
                        f"A year after a {ly} to forget, " + ("he's never been better." if kind == "best" else
                                                              f"he's well ahead of {his}."),
                        f"What a difference a year makes: {ly} was rough, this season hasn't been.",
                        f"He's a different player from the one who struggled in {ly}.")
        if kind == "best":
            return pk(sd, "It's the best season of his career.", "He's never been better.",
                        f"He's having a career-best season, well ahead of {his}.",
                        "Nothing in his career compares to this.", "He's playing at a level he's never reached before.",
                        f"It tops anything he's done; {came}.")
        if kind == "career year":
            return pk(sd, "It's a career year.", f"That's a career year for him; {came}.",
                        f"He's well ahead of {his}.", "He's outdoing his own track record by a wide margin.",
                        f"It's a big step up from {his}.", "This is the year everything is clicking for him.")
        if kind == "worst":
            return pk(sd, "It's the worst season of his career.",
                        f"He's never been worse; {came}.", "It's been a rough year by his standards.",
                        f"It's a long way from {his}.", "By his standards, it's been a lost year.", f"Nothing has gone right compared with {his}.",
                        "It's the low point of his career so far.")
        if kind == "down":
            return pk(sd, f"It's an off year by his standards; {came}.",
                        f"That's well off {his}.", "He hasn't been his normal self.",
                        "It's a step back from what he usually gives a club.", f"He's fallen short of {his}.",
                        "He hasn't found his usual form.")
        if kind == "bounce":
            return pk(sd, f"He's bounced back from a rough {c['last_year']}.",
                        f"After a down {c['last_year']}, he's back to his career norm.",
                        f"The {c['last_year']} slump looks like the exception.",
                        f"He's put a rough {c['last_year']} behind him.", f"The real him is back after {c['last_year']}.",
                        f"The off year was {c['last_year']}; this is more like it.")
        if kind == "up":
            return pk(sd, f"He's been a bit better than {his}.", f"It's a small step up from {his}.",
                        "He's running a little ahead of his career norms.", "He's been slightly better than usual.", "It's a modest uptick for him.", "He's a notch above his norm.")
        if kind == "dip":
            return pk(sd, f"He's a little below {his}.", "It's a slight dip from his usual level.",
                        "He's been a touch off his normal pace.", f"He's running a bit behind {his}.", "He's just a little off his usual pace.", "It's a minor dip, nothing more.")
        return pk(sd, "It's right in line with his track record.", "He's been his normal self.",
                    f"That's about what {his} says he is.", "He's been exactly what he's always been.",
                    "No surprises: it's a typical year for him.", "He's been as steady as ever.")

    def service(self, k):
        return N.service_seasons(self.save, self.db, k)

    @property
    def cyear(self):
        """the season contracts are told in: the one the save's count from (in the spring, the season ahead), or for
        a story of a trade made last season, that one"""
        told = self.__dict__.get("trade_day")
        if self.sched_year <= self.year or told and N.day(told).year < self.sched_year:
            return self.year
        return self.sched_year

    def pay(self, k):
        """(his pay a year, the seasons left on his deal), the season told of included"""
        pay, years = self.contracts.get(k, (self.db.salary(k), 0))
        cy = self.cyear
        if cy < self.sched_year:  # (last season's trade: his deal then, as the ledger has it, else the one he has now)
            for d in reversed(N.deals_of(self.save.get("ledger"), k)):
                if d["season"] <= cy < d["season"] + d["years"]:
                    return d["pay"], d["years"] - (cy - d["season"])
            years += self.sched_year - cy if years else 0
        return pay, years

    def control(self, k):
        """The seasons his club controls him after this one (his contract's, or until six seasons in the big
        leagues), and the year he can become a free agent after"""
        pay, years = self.pay(k)
        svc, cy = self.service(k), self.cyear
        fa = max(cy + (years - 1 if years else 0), self.year + N.FREE_AGENT_SEASONS - svc, cy)
        return fa - cy, fa

    DEAL_WORDS = {"extended": "extension", "re-signed": "deal", "signed": "deal"}

    def deal(self, k):
        """his current deal as the ledger saw it start (N.record_contracts), when it's a real one: dict(season, team,
        pay, years, kind, day, n (which season of it this is), word ("extension", "deal")), else None"""
        deals = [d for d in N.deals_of(self.save.get("ledger"), k) if d["season"] <= self.cyear]
        if not deals:
            return None
        d = dict(deals[-1])
        pay, years = self.pay(k)
        if d["kind"] not in self.DEAL_WORDS or d["pay"] != pay or d["years"] < 2:
            return None
        d["n"] = self.cyear - d["season"] + 1
        if not 1 <= d["n"] <= d["years"]:
            return None
        d["word"] = self.DEAL_WORDS[d["kind"]]
        return d

    def deal_began(self, k, year):
        """ "his extension" / "his new deal" / "his deal with the Royals" when a deal of his began that season, else "" """
        for d in N.deals_of(self.save.get("ledger"), k):
            if d["season"] == year and d["kind"] in self.DEAL_WORDS and d["years"] >= 2:
                return ("his extension" if d["kind"] == "extended" else "his new deal" if d["kind"] == "re-signed"
                        else f"his deal with the {self.club(d['team'])}")
        return ""

    def deal_text(self, k, he="He"):
        """ "He's in the second year of a three-year extension, earning $1.5M this season." or "" """
        d = self.deal(k)
        if not d:
            return ""
        money = N.money(d["pay"])
        n, yrs = d["n"], d["years"]
        what = f"{N._num(yrs)}-year {d['word']}" + (f" with the {self.club(d['team'])}"
                                                    if d["kind"] == "signed" else "")
        when = "first" if n == 1 else "final" if n == yrs else N.ORD_WORDS[n] if n < len(N.ORD_WORDS) else N._ord(n)
        end = d["season"] + yrs - 1
        return pick(f"{k}dl", f"{he}'s in the {when} year of {an(yrs)} {what}, at {money} a season.",
                    f"{he}'s earning {money} in the {when} year of {an(yrs)} {what}" +
                    ("." if n == yrs else f" that runs through {end}."),
                    f"This is the {when} year of {his_(he)} {what}" + (f" ({money} a season)." if money else "."),
                    f"{he}'s in the {when} year of {his_(he)} {what}" + (f", paying {money} a season." if money else "."),
                    f"{his_(he)[0].upper() + his_(he)[1:]} {what} is in its {when} year" + (f" ({money} a season)." if money else "."),
                    f"It's year {N._num(n)} of {an(yrs)} {what} for {'him' if he == 'He' else he}" + (f", at {money} a season." if money else "."))

    def control_text(self, k, he="He"):
        """ "He's in the last year of his deal and can become a free agent after the season." """
        dt = self.deal_text(k, he)
        if dt:  # (the deal's story, then when he can leave)
            after, fa = self.control(k)
            if after == 0:
                return dt + f" He {fa_words(k, ' this winter' if self.final or self.post else ' after the season')}."
            return dt + (f" He can't become a free agent until after {fa}."
                         if self.service(k) < N.FREE_AGENT_SEASONS and fa > self.cyear + self.pay(k)[1] - 1 else "")
        pay, years = self.pay(k)
        svc = self.service(k)
        after, fa = self.control(k)
        money = N.money(pay)
        earn = f", earning {money} this season" if money else ""
        if after == 0 and (self.final or self.post):  # (the season's over: free agency is this winter)
            paid = f" {'He' if he == 'He' else he} earned {money} this season." if money else ""
            return self.turn("ct1", k, f"{he}'s at the end of his contract and can become a free agent this winter.",
                        f"{he} can become a free agent this winter.{paid}",
                        f"{he}'s headed for free agency unless he re-signs.{paid}",
                        f"His contract is up, and he can test the market this winter." if he == "He" else
                        f"{he} is out of contract and can test the market this winter.",
                        f"{he} can sign anywhere this winter.{paid}", f"{he}'s a free agent this winter unless he re-signs.{paid}")
        if after == 0:
            paid = f" {'He' if he == 'He' else he}'s earning {money} this season." if money else ""
            return self.turn("ct2", k, f"{he}'s in the last year of his contract{earn}{',' if earn else ''} and can become a free "
                           "agent after the season.",
                        f"{he} can become a free agent after the season.{paid}",
                        f"{he}'s playing out the final year of his deal{earn}.",
                        f"{he}'ll hit free agency after the season unless he re-signs.{paid}",
                        f"{he}'s a pending free agent{earn}.", f"{he} can walk after the season{earn}." if earn else f"{he} can walk after the season.",
                        f"{he}'s in a contract year{earn}.")
        if years > 1 and self.cyear + years - 1 >= fa:
            return self.turn("ct3", k, f"{he}'s signed through {self.cyear + years - 1}{earn}.",
                        f"{he}'s under contract for {N._num(years - 1)} more season{'s' if years > 2 else ''} after this "
                        f"one{earn}.",
                        (f"His deal, paying him {money} this season, runs through {self.cyear + years - 1}." if money
                         else f"His deal runs through {self.cyear + years - 1}."),
                        f"{he}'s locked up through {self.cyear + years - 1}{earn}." if pay >= 2_000_000 else
                        f"{he}'s signed through {self.cyear + years - 1}{earn}.",
                        (f"His contract runs through {self.cyear + years - 1}" +
                         (f" and pays {money} this season." if money else ".")) if he == "He" else
                        f"{he}'s signed through {self.cyear + years - 1}{earn}.",
                        (f"There {'are' if years > 2 else 'is'} {N._num(years - 1)} more season{'s' if years > 2 else ''} "
                         f"on his deal after this one" + (f" ({money} this year)." if money else ".")) if he == "He"
                        else f"{he}'s under contract through {self.cyear + years - 1}{earn}.")
        status = "pre-arbitration" if svc < N.ARBITRATION_SEASONS else "arbitration-eligible"
        if years > 1:
            thru = self.cyear + years - 1
            return self.turn("ct4", k, f"{he}'s signed through {thru}{earn}, and can't become a free agent until after the {fa} "
                           "season.",
                        (f"His contract pays him {money} this season and runs through {thru}; free agency isn't until "
                         f"after {fa}." if money else f"His contract runs through {thru}; free agency isn't until after {fa}."),
                        f"{he}'s under contract through {thru}{earn}, and the club controls him through {fa}.",
                        f"{he}'s signed through {thru}{earn}. Free agency is a long way off: after the {fa} season.",
                        f"{he}'s locked up through {thru}{earn}{',' if earn else ''} and can't leave as a free agent until "
                        f"after {fa}." if pay >= 2_000_000 else
                        f"{he}'s signed through {thru}{earn}{',' if earn else ''} and can't leave as a free agent until "
                        f"after {fa}.",
                        f"{he}'s signed through {thru}{earn}; free agency will have to wait until after {fa}.",
                        f"{he}'s signed through {thru}{earn}, and he's the club's through {fa}.",
                        f"{he} has a deal through {thru}{earn}; the club controls him through {fa}.")
        return self.turn("ct5", k, f"{he}'s {status} and can't become a free agent until after the {fa} season.",
                    f"{he}'s {status}; his club has him through {fa}." if he == "He" else
                    f"{he}'s {status}, under club control through {fa}.",
                    f"Free agency is years away for {'him' if he == 'He' else he}: not until after {fa}." if
                    fa - self.cyear >= 3 else f"{he}'s {status}, and free agency waits until after {fa}.",
                    f"{he}'s {status}, under club control through {fa}.",
                    f"{he}'s {status}, and the club controls him through {fa}.",
                    f"{he}'s {status}; free agency is a long way off, after {fa}.",
                    f"The club has him through {fa}; he's {status}.",
                    f"{he} won't reach free agency until after {fa}; for now he's {status}.",
                    f"Cheap and under control: {"he's" if he == 'He' else he + ' is'} {status}, with free agency after {fa}.")

    def plus(self, st, pit, year=None, team=None):
        """his OPS+ or ERA+ for a season's line (st, with .team unless team is given), or None"""
        t = self.org(team or getattr(st, "team", None))
        norm = self.norms.get((year or self.year, int(self.db.teams.get(t, {}).get(4, 0))))
        if not st or not norm:
            return None
        # (a season before the dynasty keeps no walks or total bases: no OPS+)
        return N.era_plus(st, norm) if pit else (N.ops_plus(st, norm) if st.get("tb", 0) > 0 else None)

    def plus_now(self, k):
        """ "147 OPS+" / "83 ERA+" for his season so far, or "" """
        pit = self.is_pitcher(k)
        pl = self.plus(self.stats.get("pit" if pit else "bat", {}).get(k), pit)
        return f"{pl} {'ERA+' if pit else 'OPS+'}" if pl else ""

    def slash(self, st):
        """ ".285/.350/.480", or "" (a season before the dynasty: no walks or total bases)"""
        if not st or not st.get("ab") or not st.get("tb"):
            return ""
        return f"{N.rate3(st['h'] / st['ab'])}/{N.rate3(N.obp(st))}/{N.rate3(N.slg(st))}"

    def phase(self, d):
        """where a day falls in the season: "spring" (before the first game), "early" (its first third), "mid",
        "stretch" (its last third)"""
        games = self.save["games"]
        if self.post:
            games = (self.save.get("regular") or {}).get("games") or games
        days = [g["day"] for g in games]
        if not days or d is None:
            return "mid"
        first, end = min(days), max(days)
        if N.day(d).year < N.day(first).year and 4 <= N.day(d).month <= 9:  # (a season gone by: by the calendar)
            return "early" if N.day(d).month < 6 else "mid" if N.day(d).month < 8 else "stretch"
        if d < first:
            return "spring"
        f = (d - first) / max(1, end - first)
        return "early" if f < 0.34 else "mid" if f < 0.66 else "stretch"

    def when_words(self, d):
        """ "for the stretch run", "for the season ahead" ... by the phase of day d"""
        return {"spring": "for the season ahead", "early": "for the long season ahead", "mid": "for the second half",
                "stretch": "for the stretch run"}[self.phase(d)]

    def last_record(self, t):
        """(W, L): a club's last season, from its pitchers' wins and losses in the player history"""
        t = self.org(t)
        if "_last_rec" not in self.__dict__:
            big = len(self.db.franchises)
            w, l = collections.Counter(), collections.Counter()
            year = max((r["year"] for rs in self.save["history"].values() for r in rs), default=0)
            first = min((g["day"] for g in self.save["games"]), default=None)
            if first is not None and N.day(first).year == year:  # (this season's rows there: last season's the one before)
                year -= 1
            for rs in self.save["history"].values():
                for r in rs:
                    if r["year"] == year and not r["batter"] and r["team"] < big and r["stats"]:
                        w[self.db.franchises[r["team"]]] += r["stats"].get("w", 0)
                        l[self.db.franchises[r["team"]]] += r["stats"].get("l", 0)
            self._last_rec = {k: (w[k], l[k]) for k in set(w) | set(l)}
        return self._last_rec.get(t, (0, 0))

    def staff_role(self, k, t):
        """ "rotation" or "pen" (on the club's 25, out of its rotation), as the staff is set in the save now, or None"""
        try:
            i = list(self.db.franchises).index(self.org(t))
        except ValueError:
            return None
        sf = (self.save.get("staff") or {}).get(i) or {}
        if k in sf.get("rotation", ()):
            return "rotation"
        # (out of the rotation but on the club's 25: the bullpen; the relief rings' roles aren't known for sure)
        on = self.save["rosters"].get(i, [])
        return "pen" if sf.get("rotation") and k in on else None

    # ---- the club
    def gb(self, t):
        t = self.org(t)
        if self.at is not None and t in self.at:
            return self.at[t]["gb"]
        wc = min((r.get("wcgb", 99) for lg in self.wildcard.values() for r in lg if r["team"] == t), default=99)
        return min(self.leader_gb.get(t, 99), wc)

    @property
    def looking_back(self):
        """written after the season, about the season (the postseason, not as of a day in it)"""
        return self.post and self.at is None

    def standings_at(self, last):
        """{team: dict(w, l, gb, left, text, contending)} after the games of day `last` (the regular season's: in the
        postseason, from the backup before it), or None when the save doesn't have them"""
        if last in self._at_cache:
            return self._at_cache[last]
        games = self.save["games"]
        if self.post:
            reg = self.save.get("regular")
            games = reg["games"] if reg else []
        clubs = set(self.rec)
        games = [g for g in games if g["home"] in clubs and g["away"] in clubs]
        played = [g for g in games if g["played"] and g["day"] <= last]
        if len(played) < len(clubs):
            self._at_cache[last] = None
            return None
        total, w, l = collections.Counter(), collections.Counter(), collections.Counter()
        for g in games:
            total[g["home"]] += 1
            total[g["away"]] += 1
        for g in played:
            win, lose = (g["home"], g["away"]) if g["hr"] > g["ar"] else (g["away"], g["home"])
            w[win] += 1
            l[lose] += 1
        div = lambda t: int(self.db.teams.get(t, {}).get(5, 0))
        lg = lambda t: int(self.db.teams.get(t, {}).get(4, 0))
        pct = lambda t: (w[t] + 0.5) / (w[t] + l[t] + 1)
        back = lambda a, b: ((w[a] - w[b]) + (l[b] - l[a])) / 2
        leaders = {}
        for t in clubs:
            d = div(t)
            if d not in leaders or pct(t) > pct(leaders[d]):
                leaders[d] = t
        out = {}
        for t in clubs:
            lead = leaders[div(t)]
            dgb = max(0.0, back(lead, t))
            others = [o for o in clubs if lg(o) == lg(t) and o not in leaders.values()]
            best = max(others, key=pct) if others else t
            wgb = 99.0 if t in leaders.values() else max(0.0, back(best, t))
            left = total[t] - w[t] - l[t]
            gb = min(dgb, wgb)
            dname = N.DIVISIONS[div(t)]
            text = (f"in first in the {dname}" if dgb == 0 else "leading the wild card race" if wgb == 0 else
                    f"{N._back(dgb)} in the {dname}" if dgb <= wgb else f"{N._back(wgb)} in the wild card race")
            out[t] = dict(w=w[t], l=l[t], gb=gb, left=left, text=text, contending=gb <= max(4, 0.12 * left))
        self._at_cache[last] = out
        return out

    def as_of(self, last):
        """speak as of the end of day `last` (its standings), when the save has them; returns what to restore"""
        before = self.at
        self.at = self.standings_at(last)
        if self.at is None:
            self.at = {}  # (the standings then aren't in the save, or there weren't any yet: nothing said of them)
        self.guess = {}
        return before

    def contending(self, t):
        t = self.org(t)
        if t not in self.rec:
            return False
        if self.at == {}:  # (unknown then: who bought, from the deals; see as_of)
            return self.__dict__.get("guess", {}).get(t, False)
        if self.at is not None:
            return self.at.get(t, {}).get("contending", False)
        if self.post:
            return t in self.playoff
        return self.gb(t) <= max(4, 0.12 * self.left[t])

    def record(self, t):
        t = self.org(t)
        if self.at is not None and t in self.at:
            return f"{self.at[t]['w']}-{self.at[t]['l']}"
        if self.post:
            w, l = (self.regular or {}).get(t, (0, 0))
            return f"{w}-{l}" if w + l else ""
        w, l = self.rec.get(t, (0, 0))
        return f"{w}-{l}"

    @property
    def regular(self):
        """the regular season's final records in the postseason (from the backup taken before it), or None"""
        if "_regular" not in self.__dict__:
            r = self.save.get("regular")
            self._regular = ({t: tuple(r["records"][i]) for i, t in enumerate(self.db.franchises)}
                             if r and r.get("records") else None)
        return self._regular

    def paren(self, t, *more):
        """ " (84-78)", " (84-78, 3 games back in the AL Central)", or "" when there's nothing to give"""
        bits = [b for b in (self.record(t),) + more if b]
        return f" ({', '.join(bits)})" if bits else ""

    def standing_rec(self, t):
        """ "the Twins (84-78)" or "the Twins" when there's no record to give """
        r = self.record(t)
        return f"the {self.club(t)}" + (f" ({r})" if r else "")

    def spot(self, t):
        t = self.org(t)
        if t not in self.rec or self.post:
            return ""
        return N.race_spot(t, self.db, self.leader_gb, self.wildcard)

    def standing(self, t):
        """ "first in the AL Central", "3 games back in the wild card race" """
        t = self.org(t)
        if self.at is not None:
            return self.at.get(t, {}).get("text", "")
        if self.post:
            return "in the postseason" if t in self.playoff else "out of the postseason"
        if not sum(self.rec.get(t, (0, 0))):  # (opening day: everyone's in first)
            return ""
        s = self.spot(t)
        if not s:
            return ""
        over = not sum(self.left.values())
        if over and s == "Wild Card Leader":
            return "in the wild card spot"
        if s.endswith("Leader"):
            return "leading the wild card race" if s.startswith("Wild") else f"in first in the {s[:-7]}"
        gb, _, where = s.partition(" GB in ")
        gb = float(gb)
        if over and where == "Wild Card":
            return N._back(gb).replace(" back", " short of the wild card")
        return (f"{N._back(gb)} in the wild card race" if where == "Wild Card" else f"{N._back(gb)} in the {where}")

    def needs(self, t):
        return self.cn["needs"](self.org(t)) if self.org(t) in self.cn["strength"] else []

    # ---- trades
    def worth(self, t, k):
        """What k is worth to club t: a contender values him now, a club out of it his years of control and youth"""
        v = self.value(k)
        after, _ = self.control(k)
        age = self.age(k) or 28
        if self.contending(t):
            return v * (1.0 + 0.06 * min(after, 5))
        return v * (0.5 + 0.18 * min(after, 5)) * (1.15 if age <= 26 else 1.0 if age <= 30 else 0.85)

    def trade_net(self, tr, side):
        """(club, got, gave, relative net, grade) for one side of a trade (0 or 1)"""
        me, them = tr["sides"][side], tr["sides"][1 - side]
        t = self.org(me["team"])
        got = sum(self.worth(t, k) for k in them["players"])
        gave = sum(self.worth(t, k) for k in me["players"])
        rel = (got - gave) / max(0.4, got + gave)
        return dict(team=t, got=them["players"], gave=me["players"], got_w=got, gave_w=gave, rel=rel,
                    grade=next(g for x, g in GRADES if rel > x))


# ---- the trade machine ---------------------------------------------------------------------------------------------
def trade_machine(x, c):
    """The numbers the trade machine page works a deal out with, in the browser: dict(clubs [[index, contending,
    city, name]],
    players [[key, club index, name, position, age, value, seasons of control after this one, free agent after, pay,
    seasons left on his deal, line, OPS+ / ERA+]], past [[label, club A, club B, [A's players], [B's]]] (past trades
    to load), grades (GRADES)). A player's worth to a club is Ctx.worth's: a contender values him now, a club out of
    it his years of control and his youth"""
    big = len(x.db.franchises)
    led = x.save.get("ledger") or {}
    clubs = [[i, bool(x.contending(t)), x.db.city(t), x.club(t)] for i, t in enumerate(x.db.franchises)]
    keys = {k: i for i, ks in x.save["rosters"].items() if i < big for k in ks}
    past = []
    names = led.get("names") or {}
    seen = set()
    for t_ in sorted(list(led.get("trades") or []) + list(x.save.get("trades") or []), key=lambda t_: -t_["day"]):
        if len(t_["sides"]) != 2 or not all(sd["team"] in x.db.franchises for sd in t_["sides"]):
            continue
        a_, b_ = t_["sides"]
        sig = (t_["day"], tuple(sorted(a_["players"] + b_["players"])))
        if sig in seen or not a_["players"] or not b_["players"]:
            continue
        seen.add(sig)
        d_ = N.day(t_["day"])
        past.append([f"{N.AP_MONTHS[d_.month - 1]} {d_.day}, {d_.year}: {x.club(a_['team'])} and "
                     f"{x.club(b_['team'])}", x.db.franchises.index(a_["team"]), x.db.franchises.index(b_["team"]),
                     list(a_["players"]), list(b_["players"])])
        for k in a_["players"] + b_["players"]:
            keys.setdefault(k, -1)  # (gone from the big leagues: still in the deal)
        if len(past) >= 40:
            break
    players = []
    for k, i in keys.items():
        if not (((led.get("gone") or {}).get(str(k)) or [None])[0] or x.db.name(k) or (x.save.get("names") or {}).get(k) or names.get(str(k))):
            continue
        pit = x.is_pitcher(k)
        role, hand, closer = x.role(k)
        pos = ("CP" if closer else ("SP" if role == "SP" else "RP") + (" (L)" if hand == "L" else "")) if pit else \
            ({1: "C", 2: "1B", 3: "2B", 4: "3B", 5: "SS", 6: "LF", 7: "CF", 8: "RF", 9: "DH"}.get(
                N.listed_code(x.db, k)) or x.db.pos(k) or role or "") + \
            ("/" + N.second_label(x.db, k) if N.second_label(x.db, k) else "")
        after, fa = x.control(k)
        pay, years = x.pay(k)
        bat, pt = x.lines(k)
        st_ = pt if pit else bat
        pl = x.plus(st_, pit) if st_ and st_.get("outs" if pit else "ab", 0) >= 30 else None  # (not on a handful)
        players.append([k, i, x.name(k) if x.name(k) != "an unnamed player" else names.get(str(k), "?"), pos,
                        x.age(k) or 0, round(x.value(k), 3), after, fa, pay, years, x.short_line(k) or "",
                        f"{pl} {'ERA+' if pit else 'OPS+'}" if pl else ""])
    return dict(clubs=clubs, players=players, past=past, grades=[list(g) for g in GRADES], year=x.year)


# ---- the articles -------------------------------------------------------------------------------------------------
STRICT = False  # (the tests: a story that can't be written stops them)


def teller(x):
    """told(writer, ...): writer(x, ...)'s stories, or none when it fails: one story that can't be written doesn't
    stop the paper"""
    def told(writer, *args):
        one = writer in (trade_article, move_article)
        try:
            got = writer(x, *args)
            return got if one else list(got or [])
        except Exception:
            if STRICT:
                raise
            return None if one else []
    return told


def build(save, c, add):
    """Every article for this edition: [article], newest first. add(score, kind, head, body, day, teams, players)
    puts an article's headline among the stories (the articles that have no story of their own: the deadline's
    winners and losers, the free agent big board ...); c: what news05.build worked out (see there)."""
    x = Ctx(save, c)
    c["ctx"] = x  # (for the trade machine's numbers: trade_machine)
    arts = []
    told = teller(x)

    def new(kind, head, dek, d, teams, players, blocks, story=None):
        a = dict(id=f"art-{len(arts)}", kind=kind, head=head, dek=dek, day=d, teams=[x.org(t) for t in teams if t],
                 players=list(players), blocks=blocks)
        arts.append(a)
        if story is not None:
            story["art"] = a["id"]
        return a

    stories = c["stories"]
    by_trade = {id(s["trade"]): s for s in stories if s.get("trade") is not None}
    by_move = {id(s["move"]): s for s in stories if s.get("move") is not None}
    x.trade_art = {}
    for tr in save["trades"]:
        # (last season's: its story would be told with this season's numbers. In the spring the numbers are still
        # last season's, so the winter's trades, dated the new year, are told with them)
        ty = N.day(tr["day"]).year
        if ty != x.year and not (ty == x.year + 1 and x.stats.get("last_season")):
            continue
        a = told(trade_article, tr)
        if a:
            x.trade_art[id(tr)] = new(*a, story=by_trade.get(id(tr)))["id"]
    for mv in save["moves"]:
        s = by_move.get(id(mv))
        if s is None:
            continue
        a = told(move_article, mv, s)
        if a:
            new(*a, story=s)
    for a, head, body, score in told(deadline_articles, c):
        art = new(*a)
        if head:
            add(score, a[0], head, body, a[3], a[4], a[5])
            stories[-1]["art"] = art["id"]
    by_game = {}
    for a in told(game_articles, c):
        *a, rc = a
        art = new(*a)
        rc["art"] = art["id"]
        by_game[id(rc["game"])] = art["id"]
    for s in stories:
        if s.get("game") is not None and id(s["game"]) in by_game and "art" not in s:
            s["art"] = by_game[id(s["game"])]
    for a, head, body, score in told(walkoff_articles, c):
        art = new(*a)
        if head:
            add(score, a[0], head, body, a[3], a[4], a[5])
            stories[-1]["art"] = art["id"]
    for a, head, body, score, prize, lgi in told(award_articles, c):
        art = new(*a)
        named = next((s for s in stories if s.get("kind") == "Awards" and s["head"].endswith(f"named {('AL', 'NL')[lgi]} MVP")
                      ), None)
        if prize == "MVP" and named is not None:
            named["art"] = art["id"]
        else:
            add(score, a[0], head, body, a[3], a[4], a[5])
            stories[-1]["art"] = art["id"]
    for a, head, body, score in told(offseason_review, c) + told(scouting_articles, c) + told(form_articles, c) + \
            told(defense_articles, c) + told(power_rankings, c) + told(notebook_articles, c) + told(prediction_articles, c) + \
            told(revisit_articles, c) + told(fa_picks_articles, c) + told(extension_articles, c) + told(mood_articles, c) + \
            told(deal_articles, c) + \
            told(position_articles, c) + told(impact_articles, c) + told(deal_review_articles, c) + \
            told(deadline_day_articles, c):
        art = new(*a)
        if head:
            add(score, a[0], head, body, a[3], a[4], a[5])
            stories[-1]["art"] = art["id"]
    for a, st in told(brief_articles, c):
        art = new(*a)
        for s_ in (st if isinstance(st, list) else [st]):
            s_["art"] = art["id"]
    for a in told(month_articles, c):  # (the month's honors: the headlines News already has, one per league)
        art = new(*a)
        for s_ in stories:
            if s_.get("kind") == "Players of the month":
                s_["art"] = art["id"]
    for a, head, body, score, game in told(all_star_articles, c):
        art = new(*a)
        named = next((s_ for s_ in stories if s_.get("kind") == "All-Star Game"), None) if game else None
        if named is not None:
            named["art"] = art["id"]
        elif head:
            add(score, a[0], head, body, a[3], a[4], a[5])
            stories[-1]["art"] = art["id"]
    for a, head, body, score in told(season_end_articles, c):
        art = new(*a)
        if head:
            add(score, a[0], head, body, a[3], a[4], a[5])
            stories[-1]["art"] = art["id"]
    # (an article with nothing in it: none)
    arts = [a for a in arts if a["blocks"]]
    jr = lambda o: (re.sub(r"\b([JS]r)\.\.(?!\.)", r"\1.", o) if isinstance(o, str) else
                    type(o)(jr(z) for z in o) if type(o) in (list, tuple) else o)  # ("Tony Armas Jr.." at a line's end)
    for a in arts:
        unrepeat(a)
        a.update(head=jr(a["head"]), dek=jr(a["dek"]), blocks=jr(a["blocks"]))
    for s in stories:
        s.update(head=jr(s["head"]), body=jr(s["body"]))
    arts.sort(key=lambda a: -a["day"])
    return arts



# ---- the headlines with no story behind them yet: a milestone, a new division leader, a streak, a big injury, the
# players of the week -----------------------------------------------------------------------------------------------
def _pct(v):
    """a chance (a percent) as the standings page shows it: 71%, <1%, >99%"""
    return "<1%" if v < 0.5 else ">99%" if v >= 99.5 else f"{v:.0f}%"


def _season_words(x, ln):
    """x.line as a sentence: "This season: .285 with 12 HR." or "In 2007: ..." when it's an earlier season's"""
    m = re.search(r" in (\d{4})$", ln)
    ln = ln.removesuffix(" this season")
    return (f"In {m.group(1)}: {ln[:m.start()]}." if m else f"Last season: {ln}." if between_seasons(x) else
            f"This season: {ln}.")


def between_seasons(x):
    """before a season's first game: x's numbers are the last one's"""
    first = min((g["day"] for g in x.save["games"]), default=None)
    return bool(first and x.year and N.day(first).year > x.year)


def _date(d):
    d = N.day(d)
    return f"{N.AP_MONTHS[d.month - 1]} {d.day}"


def _club_games(x, t):
    """club t's played games in order: [(game, its runs, theirs, opponent, home)]"""
    out = []
    for g in sorted((g for g in x.save["games"] if g["played"] and t in (g["home"], g["away"]) and g["home"] != g["away"]),
                    key=lambda g: g["day"]):
        home = g["home"] == t
        out.append((g, g["hr"] if home else g["ar"], g["ar"] if home else g["hr"], g["away"] if home else g["home"], home))
    return out


def _next_games(x, t, n=3):
    return sorted((g for g in x.save["games"] if not g["played"] and t in (g["home"], g["away"]) and g["home"] != g["away"]),
                  key=lambda g: g["day"])[:n]


def milestone_article(x, c, s):
    m = s["milestone"]
    k, t, side, stat, label = m["player"], m["team"], m["side"], m["stat"], m["label"]
    car = (x.save.get("careers") or {}).get(side, {}).get(k)
    if not car:
        return None
    now = car[stat]
    rows = (c.get("all_time") or {}).get(label) or []
    blocks = [("p", s["body"])]
    if side == "bat":
        avg = f", a .{round(1000 * car['h'] / car['ab']):03d} career average" if car.get("ab") else ""
        n_ = lambda v, w: f"{v:,} {w}" + ("" if v == 1 else "s")
        blocks.append(("p", f"For his career: {n_(car['h'], 'hit')}, {n_(car['hr'], 'home run')}, {n_(car['rbi'], 'RBI')} "
                            f"and {n_(car['sb'], 'steal')} in {n_(car['g'], 'game')}{avg}."))
    else:
        era = f", a {27 * car['er'] / car['outs']:.2f} ERA" if car.get("outs") else ""
        blocks.append(("p", f"For his career: {car['w']}-{car['l']} with " +
                            (f"{car['sv']:,} save{'s' if car['sv'] != 1 else ''} and " if car["sv"] else "") + f"{car['so']:,} "
                            f"strikeouts in {car['g']:,} games{era}."))
    ln = x.line(k)
    if ln:
        blocks.append(("p", _season_words(x, ln)))
    # (the list goes ALL_TIME_MOST deep, and the retired players' part of it may stop sooner: nothing's said of a total
    # below it)
    floor = max(rows[-1][0], min((r[0] for r in rows if r[2] is None), default=0)) if rows else 0
    rank = N.all_time_rank(rows, now) if rows else None
    if rows and now >= floor and m.get("mark", now) >= floor:
        if "mark" in m:
            n = sum(1 for r in rows if r[0] >= m["mark"] and r[2] != k) + 1
            blocks.append(("p", f"He's the {N._inning(n)} player to reach {m['mark']:,} {label}."))
        blocks.append(("h", f"The all-time {N.list_name(label)} list"))
        mine = rank - 1 if rank else None
        lo, hi = (max(0, mine - 3), mine + 4) if mine is not None else (0, 7)
        near = [r for r in rows if r[2] != k]
        lst = []
        ranked = sorted(near + [(now, x.name(k), k)], key=lambda r: -r[0])
        for i, r in enumerate(ranked[lo:hi], lo + 1):
            lst.append(f"{N._ord(i)}: {r[1]}, {r[0]:,}" + (" (active)" if r[2] is not None and r[2] != k else ""))
        blocks.append(("ul", lst))
        above = [r for r in ranked if r[0] > now]
        if above:
            nxt = above[-1]
            blocks.append(("p", f"Next on the list: {nxt[1]}, {nxt[0] - now:,} ahead at {nxt[0]:,}."))
    return ("Milestone", s["head"], "", s["day"], [t], [k], blocks)


def standings_article(x, c, s):
    lc = s["lead_change"]
    d, top, before = lc["division"], lc["top"], lc["before"]
    blocks = [("p", s["body"])]
    rows = d["rows"]
    lst = []
    first = "tied for first" if sum(1 for r in rows if not r["gb"]) > 1 else "first"
    for r in rows:
        gb = "-" if not r["gb"] else (f"{r['gb']:g}")
        bits = [f"{r['w']}-{r['l']}", f"{gb} GB" if r["gb"] else first, f"last 10 {r['last10']}",
                f"streak {r['streak']}" if r.get("streak") else ""]
        if r.get("odds"):
            bits.append(f"{_pct(r['odds'][0])} to win the division")
        lst.append(f"{x.full(r['team'])}: " + ", ".join(b for b in bits if b))
    blocks += [("h", f"The {d['name']}"), ("ul", lst)]
    last_day = c.get("last_day")
    for t in (top, before):
        g = next(((g, mr, tr, opp, home) for g, mr, tr, opp, home in reversed(_club_games(x, t))
                  if g["day"] == last_day), None)
        if g:
            g_, mr, tr, opp, home = g
            blocks.append(("p", f"The {x.club(t)} {'beat' if mr > tr else 'lost to'} the {x.club(opp)}, "
                                f"{max(mr, tr)}-{min(mr, tr)}, {'at home' if home else 'on the road'}."))
    meet = [g for g in x.save["games"] if {g["home"], g["away"]} == {top, before}]
    played = [g for g in meet if g["played"]]
    left = [g for g in meet if not g["played"]]
    if meet:
        w = sum(1 for g in played if (g["hr"] > g["ar"]) == (g["home"] == top))
        many = lambda n_: {1: "once", 2: "twice"}.get(n_, f"{N._num(n_)} times")
        txt = f"They've met {many(len(played))} this season, the {x.club(top)} winning {N._num(w) if w else 'none'}" \
              if played else "They haven't met yet this season"
        txt += f", with {N._num(len(left))} meeting{'s' if len(left) != 1 else ''} left." if left else ", with no meetings left."
        if left:
            txt += f" The next: {_date(left[0]['day'])}."
        blocks += [("h", "Head to head"), ("p", txt)]
    return ("Standings", s["head"], "", s["day"], [top, before], [], blocks)


def streak_article(x, c, s):
    st = s["streak"]
    t, hot, n = st["team"], st["hot"], st["n"]
    games = _club_games(x, t)
    run = games[-n:]
    if len(run) < n:
        return None
    rf, ra = sum(g[1] for g in run), sum(g[2] for g in run)
    blocks = [("p", s["body"])]
    blocks.append(("p", f"Over the {N._num(n)} games the {x.club(t)} scored {rf} and allowed {ra}"
                        f" ({'+' if rf >= ra else ''}{rf - ra})."
                        + (f" They're {x.standing(t)}." if x.standing(t) else "")))
    blocks.append(("h", f"The {'wins' if hot else 'losses'}"))
    blocks.append(("ul", [f"{_date(g['day'])}: {'vs.' if home else 'at'} {x.club(opp)}, {mr}-{tr}"
                          for g, mr, tr, opp, home in run]))
    # the club's longest of the kind this season
    best, cur = 0, 0
    for g in games:
        won = g[1] > g[2]
        cur = cur + 1 if won == hot else 0
        best = max(best, cur)
    if best > n:
        blocks.append(("p", f"Their longest {'winning' if hot else 'losing'} streak this season is {N._num(best)}."))
    elif len(games) > n:
        blocks.append(("p", f"It's their longest {'winning' if hot else 'losing'} streak of the season."))
    nxt = _next_games(x, t)
    if nxt:
        blocks += [("h", "Next up"), ("ul", [f"{_date(g['day'])}: {'vs.' if g['home'] == t else 'at'} "
                                             f"{x.club(g['away'] if g['home'] == t else g['home'])}" for g in nxt])]
    return ("Streak", s["head"], "", s["day"], [t], [], blocks)


def injury_article(x, c, s):
    inj = s["injury"]
    k, t = inj["player"], inj["team"]
    if t not in x.db.franchises and x.org(t) not in x.db.franchises:
        return None
    blocks = [("p", s["body"])]
    ln = x.line(k)
    note = x.career_note(k, seed=f"{k}inj")
    if ln or note:
        blocks.append(("p", " ".join(z for z in ((_season_words(x, ln) if ln else ""), note) if z)))
    pos = x.db.pos(k)
    codes, second = x.save.get("pos_codes") or {}, x.save.get("sec_codes") or {}
    mine = codes.get(k)
    last_ = f" ({x.year} numbers)" if between_seasons(x) else ""
    roster = next((ks for i, ks in x.save["rosters"].items() if i < len(x.db.franchises)
                   and x.db.franchises[i] == x.org(t)), [])
    if mine not in (None, 0, 10):
        depth = [p for p in roster if p != k and (codes.get(p) == mine or second.get(p) == mine)]
        depth.sort(key=lambda p: (-x.value(p), p))
        if depth:
            spot = {"C": "catches", "DH": "is the DH", "OF": "plays the outfield", "IF": "plays the infield"}.get(
                pos, f"plays {NEED_WORDS.get(pos, pos)}")
            blocks += [("h", f"Who {spot}" + last_), ("ul", [f"{x.name(p)}" + (f": {x.short_line(p)}" if x.short_line(p)
                                                                             else "") for p in depth[:4]])]
    elif mine in (0, 10):
        same = [p for p in roster if p != k and codes.get(p) == mine]
        if same:
            blocks += [("h", "The rest of the " + ("rotation" if mine == 0 else "bullpen") + last_),
                       ("ul", [f"{x.name(p)}" + (f": {x.short_line(p)}" if x.short_line(p) else "") for p in same[:5]])]
    stand = x.standing(t)
    if stand and x.org(t) in x.rec and not x.post:
        w, l_ = x.rec[x.org(t)]
        blocks.append(("p", f"The {x.club(t)} are {w}-{l_}, {stand}."))
    return ("Injury", s["head"], "", s["day"], [t], [k], blocks)


def week_article(x, c, stories):
    wk = c.get("week")
    if not wk:
        return None
    blocks = [("p", f"The best hitter and pitcher in each league over the last {N._num(wk['days'])} days, and the "
                    "runners-up.")]
    for lgi, name in ((0, "American League"), (1, "National League")):
        best = wk["leagues"].get(lgi) or {}
        if "hitter" not in best:
            continue
        blocks.append(("h", name))
        for role, many in (("hitter", "hitters"), ("pitcher", "pitchers")):
            if role not in best:
                continue
            k, t, line = best[role]
            ln = x.line(k)
            blocks.append(("p", f"{x.who(k)} ({x.club(t)}): {line}." + (" " + _season_words(x, ln) if ln else "")))
            ups = [r for r in best.get(many, [])[1:3]]
            if ups:
                blocks.append(("note", "Also: " + "; ".join(f"{x.name(k_)} ({x.club(t_)}), {l_}" for k_, t_, l_, _ in ups) + "."))
    if len(blocks) < 3:
        return None
    head = next((s_["head"] for s_ in stories if s_.get("kind") == "Players of the week"), "Players of the week")
    teams = [r[1] for lg in wk["leagues"].values() for key in ("hitter", "pitcher") if key in lg for r in [lg[key]]]
    players = [r[0] for lg in wk["leagues"].values() for key in ("hitter", "pitcher") if key in lg for r in [lg[key]]]
    return ("Players of the week", head, "", x.today, teams, players, blocks)


def brief_articles(x, c):
    """[(article, story)] for the headlines that have no story of their own: each milestone, new division leader,
    streak and big injury, and one for the week's honors (both leagues)"""
    out = []
    makers = (("milestone", milestone_article), ("lead_change", standings_article), ("streak", streak_article),
              ("injury", injury_article))
    for s in c["stories"]:
        if s.get("art"):
            continue
        for key, make in makers:
            if key in s:
                if key == "injury" and not (s.get("big_club") and (s["injury"]["days"] >= 10 or s["injury"]["season"])):
                    break
                try:
                    a = make(x, c, s)
                except (KeyError, TypeError, ZeroDivisionError, ValueError, IndexError):
                    a = None
                if a and len(a[6]) >= 2:
                    out.append((a, s))
                break
    try:
        a = week_article(x, c, c["stories"])
    except (KeyError, TypeError, ValueError, IndexError):
        a = None
    if a:
        out.append((a, [s for s in c["stories"] if s.get("kind") == "Players of the week"]))
    return out


def month_articles(x, c):
    """The month's best, a story: each league's player and pitcher of the month (their month in full, their
    season so far, how their club did), the runners-up, and the month's best and worst clubs"""
    mo = c.get("month")
    if not mo:
        return []
    mname = datetime.date(2000, mo["month"], 1).strftime("%B")
    seed = f"{mo['year']}{mo['month']}pm"
    P = lambda tag, *o: pick(seed + tag, *o)
    recs = {x.org(t): r for t, r in (mo.get("records") or {}).items()}

    def rec(t):
        r = recs.get(x.org(t))
        return f"{r[0]}-{r[1]}" if r else ""

    def bat_line(d):
        ab, h = d.get("ab", 0), d.get("h", 0)
        pa = ab + d.get("bb", 0) + d.get("sf", 0)
        avg, obp, slg = (h / ab if ab else 0), ((h + d.get("bb", 0)) / pa if pa else 0), (d.get("tb", 0) / ab if ab else 0)
        bits = [f"{d.get('hr', 0)} HR", f"{d.get('rbi', 0)} RBI", f"{d.get('r', 0)} run{'s' if d.get('r', 0) != 1 else ''}"]
        if d.get("sb"):
            bits.append(f"{d['sb']} steal{'s' if d['sb'] != 1 else ''}")
        return f"{N.rate3(avg)}/{N.rate3(obp)}/{N.rate3(slg)}", f"{h}-for-{ab}", listed(bits)

    def pit_line(d):
        outs = d.get("outs", 0)
        era = 27 * d.get("er", 0) / outs if outs else 0
        wl = f"{d.get('w', 0)}-{d.get('l', 0)}" if d.get("w") or d.get("l") else ""
        return era, wl, ip(outs), d.get("so", 0), d.get("sv", 0)

    blocks = [("p", P("i", f"The best of {mname}, league by league.", f"Who owned {mname}, and who was close behind.",
                      f"{mname}'s top performers in each league, and the clubs that made the most of the month."))]
    if mo.get("days") and mo["days"] < 12:
        blocks[0] = ("p", blocks[0][1] + f" (A short month on the schedule: {N._num(mo['days'])} days of games.)")
    heads, players, teams = [], [], []
    for lgi, best in sorted(mo["leagues"].items()):
        if "hitter" not in best:
            continue
        lg = ("American League", "National League")[lgi]
        blocks.append(("h", lg))
        won = []
        hs = best.get("hitters") or []
        if hs:
            k, t, _, d = hs[0]
            slash, hits, more = bat_line(d)
            sl = x.short_line(k)
            r_ = rec(t)
            won.append((f"Player of the Month: {x.name(k)}, {x.club(t)}",
                        P(f"h{lgi}", f"The {x.describe(k)} hit {slash} in {mname} ({hits}), with {more}.",
                          f"He went {hits} in {mname}: {slash}, {more}.",
                          f"The {x.describe(k)} put up {slash} in {mname}, {hits} with {more}.") +
                           (f" He's at {sl} for the season." if sl else "") +
                           (P(f"hr{lgi}", f" The {x.club(t)} went {r_} in the month.",
                              f" His club went {r_} in {mname}.") if r_ else "")))
            heads.append(x.name(k))
            players.append(k)
            teams.append(t)
        ps = best.get("pitchers") or []
        if ps:
            k, t, _, d = ps[0]
            era, wl, ip_, so, sv = pit_line(d)
            sl = x.short_line(k)
            what = (f"went {wl} with a {era:.2f} ERA" if wl else f"had a {era:.2f} ERA") + f" in {ip_} innings, with {so} strikeouts" + \
                (f" and {sv} saves" if sv else "")
            won.append((f"Pitcher of the Month: {x.name(k)}, {x.club(t)}",
                        P(f"p{lgi}", f"The {x.describe(k)} {what}.", f"He {what} in {mname}.",
                          f"In {mname} he {what}.") + (f" His season: {sl}." if sl else "")))
            players.append(k)
            teams.append(t)
        if won:
            blocks.append(("ol", won))
        rest = []
        for k, t, _, d in hs[1:3]:
            slash, hits, more = bat_line(d)
            rest.append(f"{x.name(k)} ({x.club(t)}): {slash}, {d.get('hr', 0)} HR, {d.get('rbi', 0)} RBI")
        for k, t, _, d in ps[1:3]:
            era, wl, ip_, so, sv = pit_line(d)
            rest.append(f"{x.name(k)} ({x.club(t)}): " + (f"{wl}, " if wl else "") + f"{era:.2f} ERA in {ip_} IP" +
                        (f", {sv} saves" if sv else ""))
        if rest:
            blocks.append(("p", P(f"r{lgi}", "Also in the running:", "Close behind:", "The runners-up:")))
            blocks.append(("ul", rest))
    if recs:
        ranked = sorted(((r[0] / max(1, r[0] + r[1]), r[0], t) for t, r in recs.items() if r[0] + r[1] >= 5), reverse=True)
        if len(ranked) >= 4:
            hot = [t for *_, t in ranked[:2]]
            cold = [t for *_, t in ranked[-2:]][::-1]
            blocks.append(("h", "The clubs"))
            blocks.append(("p", P("c", f"The month's best: the {x.club(hot[0])} ({rec(hot[0])}) and the {x.club(hot[1])} "
                                       f"({rec(hot[1])}). The worst: the {x.club(cold[0])} ({rec(cold[0])}) and the "
                                       f"{x.club(cold[1])} ({rec(cold[1])}).",
                                  f"No club had a better {mname} than the {x.club(hot[0])}, {rec(hot[0])}; the "
                                  f"{x.club(hot[1])} were next at {rec(hot[1])}. At the other end, the "
                                  f"{x.club(cold[0])} went {rec(cold[0])} and the {x.club(cold[1])} {rec(cold[1])}.")))
    if not heads:
        return []
    head = f"{listed(heads)}: {mname}'s best" if len(heads) > 1 else f"{heads[0]} leads {mname}'s best"
    dek = P("d", f"The players and pitchers of the month in each league, and the runners-up.",
            f"Who ruled {mname}, in each league.")
    return [("Players of the month", head, dek, c["today"], teams, players, blocks)]


# (sentences that two players in one story can both get: said again, another way)
_OUTLOOK = [["He projects as a useful big-leaguer, more role player than star.",
             "The ceiling looks like a bench or depth role.", "He's more depth than difference-maker.",
             "He's a useful part, not a cornerstone.", "Think of him as a role player."],
            ["For now he's organizational depth.", "He's a long shot to be more than depth.", "He's a depth piece.",
             "He's roster filler for now."],
            ["He's more organizational depth than prospect.", "He's a long shot to be more than depth.",
             "He's more of a throw-in than a centerpiece.", "Don't expect to see him in the big leagues soon."]]
_AGAIN = [(re.compile(r"Free agency is years away for him: not until after (\d{4})\."),
           ["He can't become a free agent until after \\1.", "He's under club control through \\1."]),
          (re.compile(r"He looks like ((?:a|an) .+)\."), ["Scouts see \\1.", "He has the look of \\1."]),
          (re.compile(r"He could be ((?:a|an) .+)\."), ["He has a real shot at being \\1.", "He's close to being \\1."]),
          (re.compile(r"He has a real shot at being ((?:a|an) .+)\."), ["He could be \\1.", "He's close to being \\1."]),
          (re.compile(r"He projects as (.+), and maybe more\."), ["Scouts see \\1, with room to grow.",
                                                                 "He has the look of \\1 for years to come."]),
          (re.compile(r"He can't become a free agent until after (\d{4})\."),
           ["Free agency is years away for him: not until after \\1.", "He's under club control through \\1.",
            "The club controls him through \\1."]),
          (re.compile(r"The club has him through (\d{4}); he's pre-arbitration\."),
           ["He's pre-arbitration, under club control through \\1.", "He's cheap for now, and theirs through \\1."]),
          (re.compile(r"He's pre-arbitration, under club control through (\d{4})\."),
           ["The club has him through \\1; he's pre-arbitration.", "He's cheap for now, and theirs through \\1."]),
          (re.compile(r"His contract pays him (\S+) this season and runs through (\d{4}); free agency isn't until "
                      r"after (\d{4})\."),
           ["He's under contract through \\2 at \\1 a season, and free agency waits until after \\3.",
            "He's signed through \\2 ({\\1} this year); he can't leave as a free agent until after \\3."
            .replace("{", "").replace("}", "")])]


def unrepeat(a):
    """A sentence said twice in one article (two players in a trade can draw the same line): the second time, said
    another way where there is one"""
    seen = set()

    def fix(text):
        parts = re.split(r"(?<=[.!?]) (?=[A-Z])", text)
        changed = False
        for j, sent in enumerate(parts):
            if sent in seen:
                alt = None
                for group in _OUTLOOK:
                    if sent in group:
                        alt = next((o for o in group if o not in seen), None)
                        break
                if alt is None:
                    for pat, outs in _AGAIN:
                        m = pat.fullmatch(sent)
                        if m:
                            alt = next((o2 for o2 in (m.expand(o) for o in outs) if o2 not in seen), None)
                            break
                if alt:
                    parts[j], changed = alt, True
                    sent = alt
            seen.add(sent)
        return " ".join(parts) if changed else text
    for i, b in enumerate(a["blocks"]):
        if b[0] == "p" and isinstance(b[1], str):
            a["blocks"][i] = (b[0], fix(b[1])) + tuple(b[2:])
        elif b[0] == "ol":
            a["blocks"][i] = (b[0], [((it[0], fix(it[1])) + tuple(it[2:])) if isinstance(it, tuple) and len(it) > 1
                                     and isinstance(it[1], str) else it for it in b[1]]) + tuple(b[2:])


# ---- preseason predictions, and how they did -------------------------------------------------------------------------
def team_strength(x, t):
    """a club's roster on paper: its nine best hitters, five best starters and three best relievers by value"""
    i = x.db.franchises.index(t) if t in x.db.franchises else None
    keys = x.save["rosters"].get(i, []) if i is not None else []
    hit = sorted((x.value(k) for k in keys if not x.is_pitcher(k)), reverse=True)[:9]
    arms = [k for k in keys if x.is_pitcher(k)]
    sp = sorted((x.value(k) for k in arms if x.role(k)[0] == "SP"), reverse=True)[:5]
    rp = sorted((x.value(k) for k in arms if x.role(k)[0] != "SP"), reverse=True)[:3]
    return sum(hit) + sum(sp) + 0.5 * sum(rp)


def _preview_picks(x, p):
    """The picks past the standings, from the predicted wins and the rosters on paper: each league's wild card,
    pennant winner, the World Series, and each league's MVP, Cy Young and Rookie of the Year.
    {"wild": {lg: t}, "pennant": {lg: t}, "ws": [winner, loser], "awards": {lg: {prize: key}}} (ids as strings)"""
    wins = {int(t): w for t, w in p["wins"].items()}
    lg_of = lambda t: int(x.db.teams.get(t, {}).get(4, 0))
    st = {t: team_strength(x, t) for t in wins}
    order = lambda t: (wins[t], st[t])
    winners = {int(ts[0]) for d, ts in p["divisions"].items() if 0 <= int(d) < 6}
    out = dict(wild={}, pennant={}, ws=[], awards={})
    for lg in (0, 1):
        clubs = [t for t in wins if lg_of(t) == lg]
        rest = sorted((t for t in clubs if t not in winners), key=order, reverse=True)
        if rest:
            out["wild"][str(lg)] = str(rest[0])
        field = [t for t in clubs if t in winners] + rest[:1]
        if field:
            out["pennant"][str(lg)] = str(max(field, key=order))
    if len(out["pennant"]) == 2:
        a, b = (int(v) for v in out["pennant"].values())
        out["ws"] = [str(a), str(b)] if order(a) >= order(b) else [str(b), str(a)]
    big = len(x.db.franchises)
    roster = {k: x.db.franchises[i] for i, ks in x.save["rosters"].items() if i < big for k in ks}

    def rookie(k):
        ab = outs = 0
        for r in x.save["history"].get(k, []):
            if r["team"] < big and r["stats"]:
                ab += r["stats"].get("ab", 0) if r["batter"] else 0
                outs += r["stats"].get("outs", 0) if not r["batter"] else 0
        return ab <= 130 and outs <= 150
    for lg in (0, 1):
        ks = [k for k, t in roster.items() if lg_of(t) == lg]
        hit = sorted((k for k in ks if not x.is_pitcher(k)), key=x.value, reverse=True)
        sp = sorted((k for k in ks if x.is_pitcher(k) and x.role(k)[0] == "SP"), key=x.value, reverse=True)
        new = sorted((k for k in ks if rookie(k)), key=x.value, reverse=True)
        out["awards"][str(lg)] = {n: k for n, k in (("MVP", hit[0] if hit else None), ("Cy Young", sp[0] if sp else None),
                                                    ("Rookie", new[0] if new else None)) if k is not None}
    return out


def prediction_articles(x, c):
    """In the spring (and the season's first days), League News' picks: each division's order with a win total, from
    the rosters on paper, made once a season and kept in the ledger (save["ledger"]["predictions"]) so every edition
    shows the same picks; when the season's over, how they did. [(article, head, body, score)]"""
    led = x.save.get("ledger")
    if led is None:
        return []
    preds = led.setdefault("predictions", {})
    start, early = season_start(x)
    if not start and not (x.post or x.final):
        return []
    # (the season the schedule's for: in the spring, not last season's stats; in the postseason, the season's)
    year = str(N.day(start).year) if start else str(x.year)
    played = sum(1 for g in x.save["games"] if g["played"])
    teams = list(x.db.franchises)
    out = []
    sched = collections.Counter(t_ for g in x.save["games"] for t_ in (g["home"], g["away"]))
    length = max(sched.values(), default=162) or 162
    if x.save["games"] and N.day(max(g["day"] for g in x.save["games"])).month <= 3:
        # (a spring save: its schedule is spring training's, so the season's length is last season's)
        length = ((led.get("seasons") or {}).get(str(int(year) - 1)) or {}).get("length") or 162
    redo = year in preds and preds[year].get("length") != length and played == 0 and not x.post
    if (year not in preds or redo) and early and not x.post and played <= 30:
        st = {t: team_strength(x, t) for t in teams}
        mean = sum(st.values()) / len(st)
        sd = (sum((v - mean) ** 2 for v in st.values()) / len(st)) ** 0.5 or 1
        wins = {t: round(length / 2 + (st[t] - mean) / sd * 0.065 * length) for t in teams}
        divs = {}
        for t in teams:
            divs.setdefault(int(x.db.teams.get(t, {}).get(5, -1)), []).append(t)
        preds[year] = dict(wins={str(t): wins[t] for t in teams}, length=length,
                           divisions={str(d): [str(t) for t in sorted(ts, key=lambda t: -wins[t])] for d, ts in divs.items()})
        led["dirty"] = True
    p = preds.get(year)
    if not p:
        return []
    if early and not x.post and played == 0 and "picks" not in p:
        p["picks"] = _preview_picks(x, p)
        led["dirty"] = True
    if early and not x.post:
        units = _unit_ranks(x)
        units_x = _preview_extras(x, c, year, led)
        said = set()  # (the clubs' blurbs: each way of saying a thing once before it repeats)
        blocks = [("p", pick(year + "pp", "How we see each division finishing, with a win total for every club, from the "
                             "rosters on paper. We'll check back when the season's over.",
                             "Our picks for the season, division by division. Hold us to them: we'll grade ourselves "
                             "at the end.",
                             "Before the first pitch, our call on every division. We'll see how it holds up.",
                             "Every division, every club, a win total. Save this one; we'll check it in the fall.",
                             "Here's how we think the standings will look when it's all over.",
                             "Our preseason predictions: a finish and a win total for all 30 clubs."))]
        for d in sorted(p["divisions"], key=int):
            if not 0 <= int(d) < 6:
                continue
            blocks.append(("h", N.DIVISIONS[int(d)]))
            note = _division_note(x, p, d, year, led)
            if note:
                blocks.append(("p", note))
            blocks.append(("ol", [(f"{i}. {x.club(int(t))}, {p['wins'][t]}-{p['length'] - p['wins'][t]}",
                                   _team_blurb(x, p, int(t), i, year, led, units, said, units_x))
                                  for i, t in enumerate(p["divisions"][d], 1)]))
        pk = p.get("picks") or {}
        lgs = ("AL", "NL")
        if pk.get("pennant"):
            rows = []
            for lg in ("0", "1"):
                if lg in pk.get("wild", {}):
                    rows.append(f"{lgs[int(lg)]} wild card: the {x.club(int(pk['wild'][lg]))}")
            for lg in ("0", "1"):
                if lg in pk["pennant"]:
                    rows.append(f"{lgs[int(lg)]} pennant: the {x.club(int(pk['pennant'][lg]))}")
            if pk.get("ws"):
                w_, l_ = (int(v) for v in pk["ws"])
                rows.append(f"World Series: the {x.club(w_)} over the {x.club(l_)}")
            blocks.append(("h", "The postseason"))
            blocks.append(("ul", rows))
            if pk.get("ws"):
                w_ = int(pk["ws"][0])
                ace = _best(x, w_, "SP")
                bat = _best(x, w_, "bat")
                why = [f"{x.name(bat)} in the middle of the order" if bat else "",
                       f"{x.name(ace)} at the front of the rotation" if ace else ""]
                why = [w for w in why if w]
                blocks.append(("p", pick(year + "wsp", f"Our champion: the {x.club(w_)}, with {listed(why)}." if why else
                                         f"Our champion: the {x.club(w_)}.",
                                         f"We'll take the {x.club(w_)} to win it all" + (f", behind {listed(why)}." if why else "."),
                                         f"The {x.club(w_)} have the best roster on paper" + (f": {listed(why)}." if why else "."),
                                         f"Nobody looks deeper than the {x.club(w_)}" + (f", with {listed(why)}." if why else "."))))
        if pk.get("awards"):
            rows = []
            for lg in ("0", "1"):
                for prize, word in (("MVP", "MVP"), ("Cy Young", "Cy Young"), ("Rookie", "Rookie of the Year")):
                    k = pk["awards"].get(lg, {}).get(prize)
                    if k is not None:
                        t_ = x.club_of(k)
                        rows.append(f"{lgs[int(lg)]} {word}: {x.name(k)}" + (f", {x.club(t_)}" if t_ is not None else "")
                                    + (f" ({x.describe(k)})" if prize == "Rookie" else ""))
            blocks.append(("h", "Award picks"))
            blocks.append(("ul", rows))
        rf = _risers(x, p, year, led)
        if rf:
            blocks.append(("h", "Up and down"))
            blocks.append(("p", rf))
        champs = [x.club(int(p["divisions"][d][0])) for d in sorted(p["divisions"], key=int) if 0 <= int(d) < 6]
        head = pick(year + "ph", f"Our {year} picks: {champs[0]}, {champs[1]} and more",
                    f"How we see {year} playing out", f"Picking the {year} division winners", f"{year} predictions: every division",
                    f"Our call on {year}: {champs[0]}, {champs[1]} and the rest", f"Who wins in {year}? Our picks",
                    f"The {year} standings, before they happen")
        out.append((("Predictions", head, "Every division's finish and a win total for each club.",
                     start or x.today, [int(p["divisions"][d][0]) for d in p["divisions"] if 0 <= int(d) < 6], [],
                     blocks), head, f"Our picks to win the divisions: {listed(champs)}.", N.WEIGHTS["week"] * 1.1))
    elif x.post or x.final:
        reg = x.save.get("regular") if x.post else None  # (in the postseason: the regular season's final records)
        if x.post and not reg:
            return out
        if reg:
            recs = {t: tuple(reg["records"].get(i, (0, 0))) for i, t in enumerate(x.db.franchises)}
        else:
            recs = {t: tuple(x.rec.get(t, (0, 0))) for t in teams}
        rows, hits, misses = [], 0, []
        for d in sorted(p["divisions"], key=int):
            if not 0 <= int(d) < 6:
                continue
            picked = int(p["divisions"][d][0])
            actual = max((int(t) for t in p["divisions"][d]), key=lambda t: recs.get(t, (0, 0))[0])
            ok = picked == actual
            hits += ok
            rows.append(f"{N.DIVISIONS[int(d)]}: we picked the {x.club(picked)}; "
                        + ("they won it." if ok else f"the {x.club(actual)} won it."))
        for t, w in p["wins"].items():
            real = recs.get(int(t), (None, None))[0]
            if real is not None:
                misses.append((real - w, int(t), w, real))
        misses.sort()
        blocks = [("p", f"We picked {N._num(hits)} of six division winners." +
                   (" Not bad." if hits >= 4 else " Room to improve." if hits <= 2 else ""))]
        blocks.append(("h", "The divisions"))
        blocks.append(("ul", rows))
        pk = p.get("picks") or {}
        sea = (led.get("seasons") or {}).get(year) or {}
        extra = []
        if pk.get("ws") and sea.get("champion") is not None:
            w_ = int(pk["ws"][0])
            extra.append(f"World Series: we picked the {x.club(w_)}; " +
                         ("they won it." if sea["champion"] == w_ else f"the {x.club(sea['champion'])} won it."))
        races = c.get("awards") or {}
        for lg, prizes in sorted((pk.get("awards") or {}).items()):
            for prize, word in (("MVP", "MVP"), ("Cy Young", "Cy Young"), ("Rookie", "Rookie of the Year")):
                k = prizes.get(prize)
                won = (races.get(int(lg)) or {}).get(prize) or []
                if k is None or not won:
                    continue
                w_ = won[0][0]
                extra.append(f"{('AL', 'NL')[int(lg)]} {word}: we picked {x.name(k)}; " +
                             ("he's the one." if w_ == k else f"it's {x.name(w_)}."))
        if extra:
            blocks.append(("h", "The rest of our picks"))
            blocks.append(("ul", extra))
        if misses:
            lines = []
            for diff, t, w, real in [misses[-1], misses[-2]] if len(misses) > 1 else misses[-1:]:
                lines.append(f"The {x.club(t)}: we had them at {w} wins; they won {real}.")
            for diff, t, w, real in misses[:2]:
                lines.append(f"The {x.club(t)}: we had them at {w} wins; they won {real}.")
            blocks.append(("h", "Our biggest misses"))
            blocks.append(("ul", lines))
        head = pick(year + "pg", f"Grading our {year} picks: {N._num(hits)} of six", f"How our {year} predictions held up", f"Our {year} picks, graded",
                    f"We picked six division winners in {year}. We got {N._num(hits)}.", f"Checking our {year} predictions",
                    f"Report card: our {year} division picks")
        out.append((("Predictions", head, "The preseason picks against how it went.", x.today,
                     [int(p["divisions"][d][0]) for d in p["divisions"] if 0 <= int(d) < 6], [], blocks), head,
                    f"We called {N._num(hits)} of six division winners.", N.WEIGHTS["week"]))
    return out


def _best(x, t, what):
    """a club's best hitter ("bat") or starter ("SP") on paper, or None"""
    i = x.db.franchises.index(t) if t in x.db.franchises else None
    ks = x.save["rosters"].get(i, []) if i is not None else []
    if what == "bat":
        ks = [k for k in ks if not x.is_pitcher(k)]
    else:
        ks = [k for k in ks if x.is_pitcher(k) and x.role(k)[0] == "SP"]
    return max(ks, key=x.value, default=None)


def _last_wins(led, year, t, length):
    """a club's wins last season, scaled to this season's length; None without them"""
    last = (led.get("seasons") or {}).get(str(int(year) - 1)) or {}
    r = (last.get("standings") or {}).get(str(t))
    if not r or not (r[0] + r[1]):
        return None
    return round(r[0] / (r[0] + r[1]) * length), r[0], r[1]


def _division_note(x, p, d, year, led):
    """a few sentences on a division's picks: the favorite and why, how close it is, the club at the bottom"""
    ts = [int(t) for t in p["divisions"][d]]
    if len(ts) < 2:
        return ""
    w = {t: p["wins"][str(t)] for t in ts}
    top, second, low = ts[0], ts[1], ts[-1]
    gap = w[top] - w[second]
    seed = f"{year}{d}dn"
    bat, ace = _best(x, top, "bat"), _best(x, top, "SP")
    who = [f"{x.name(bat)} anchoring the lineup" if bat else "", f"{x.name(ace)} leading the rotation" if ace else ""]
    who = [s for s in who if s]
    if gap <= 1:
        race = pick(seed + "r", f"This one's a coin flip: we have the {x.club(top)} by a game over the {x.club(second)}.",
                    f"Too close to call, but we'll take the {x.club(top)} over the {x.club(second)} by a hair.",
                    f"The {x.club(top)} and the {x.club(second)} look even; we give the {x.club(top)} the edge.")
    elif gap <= 4:
        race = pick(seed + "r", f"We like the {x.club(top)}, but the {x.club(second)} are only {gap} games back in our "
                                f"projection.", f"The {x.club(top)} are the pick, with the {x.club(second)} close behind.",
                    f"It should be a race: the {x.club(top)} over the {x.club(second)} by {gap}.")
    else:
        race = pick(seed + "r", f"The {x.club(top)} are the class of the division, {gap} games clear of the "
                                f"{x.club(second)} on paper.", f"This shouldn't be close: the {x.club(top)} by {gap}.",
                    f"Nobody in the division matches {x.poss(top)} roster.")
    return race


def _unit_ranks(x):
    """each club's lineup (its nine best hitters) and rotation (its five best starters) and bullpen (its three best
    relievers) on paper, ranked in the majors: {club: {"bat": rank, "sp": rank, "rp": rank}}"""
    big = len(x.db.franchises)
    sums = {}
    for i, t in enumerate(x.db.franchises):
        ks = x.save["rosters"].get(i, [])
        hit = sorted((x.value(k) for k in ks if not x.is_pitcher(k)), reverse=True)[:9]
        sp = sorted((x.value(k) for k in ks if x.is_pitcher(k) and x.role(k)[0] == "SP"), reverse=True)[:5]
        rp = sorted((x.value(k) for k in ks if x.is_pitcher(k) and x.role(k)[0] != "SP"), reverse=True)[:3]
        sums[t] = {"bat": sum(hit), "sp": sum(sp), "rp": sum(rp)}
    out = {t: {} for t in sums}
    for u in ("bat", "sp", "rp"):
        for r, t in enumerate(sorted(sums, key=lambda t: -sums[t][u]), 1):
            out[t][u] = r
    return out


def _preview_extras(x, c, year, led):
    """what other parts of the paper know about each club, for its preview blurb: the winter's grade (the offseason
    review), its top prospect (the farm report), who starts the season hurt, and last season's finish.
    {club: dict(grade, prospect (key, level), hurt [(key, days)], last ("won the division" / "champions" ...))}"""
    out = collections.defaultdict(dict)
    for t, g in (c.get("winter_grades") or {}).items():
        out[x.org(t)]["grade"] = g
    try:
        ref = N.day(x.today) if x.today else None
        farm = N.farm_report(x.save, x.db, x.stats, ref) if ref and x.stats else {}
    except Exception:
        farm = {}
    for k, ft, age, _ in (farm or {}).get("prospects", []):
        o = x.org(ft)
        if "prospect" not in out[o]:
            lvl = x.db.level(ft) if hasattr(x.db, "level") else ""
            out[o]["prospect"] = (k, lvl)
    big = len(x.db.franchises)
    on = {k: x.db.franchises[i] for i, ks in x.save["rosters"].items() if i < big for k in ks}
    vals = sorted((x.value(k) for k in on), reverse=True)
    out["stars"] = {k for k in on if vals and x.value(k) >= vals[min(30, len(vals) - 1)]}  # (the 30 best in the majors)
    for h in x.save.get("hurt") or []:
        t = on.get(h["player"])
        if t is not None and h.get("days", 0) >= 15 and x.value(h["player"]) >= 0.5:
            out[t].setdefault("hurt", []).append((h["player"], h["days"]))
    sea = (led.get("seasons") or {}).get(str(int(year) - 1)) or {}
    st = sea.get("standings") or {}
    if st:
        best = {}
        for t, r in st.items():
            d = r[2] if len(r) > 2 else None
            if d is not None and (d not in best or r[0] > best[d][1]):
                best[d] = (int(t), r[0])
        for d, (t, _) in best.items():
            out[t]["last"] = "division"
    if sea.get("champion") is not None:
        out[sea["champion"]]["last"] = "champion"
    if sea.get("runner_up") is not None and out[sea["runner_up"]].get("last") != "champion":
        out[sea["runner_up"]]["last"] = "pennant"
    return out


def _team_blurb(x, p, t, place, year, led, units, used=None, extras=None):
    """a few sentences on one club's outlook: its best hitter and starter, what's strong and what's weak on paper, a
    newcomer worth watching, and where that leaves it against last season (used: the ways of saying a thing already
    used in this story, so the clubs' blurbs don't all read alike)"""
    seed = f"{year}{t}tb"
    used = used if used is not None else set()

    def P(tag, *o):
        n_ = zlib.crc32(f"{seed}{tag}".encode())
        order = [(n_ + i) % len(o) for i in range(len(o))]
        i_ = next((i for i in order if (tag, i) not in used), None)
        if i_ is None:
            used.difference_update({(tag, i) for i in range(len(o))})
            i_ = order[0]
        used.add((tag, i_))
        return o[i_]
    u = units.get(t, {})
    n = len(units) or 30
    club = x.club(t)
    bat, ace = _best(x, t, "bat"), _best(x, t, "SP")
    out = []
    # the strength and the weakness
    words = {"bat": ("lineup", "offense"), "sp": ("rotation", "starting pitching"), "rp": ("bullpen", "relief corps")}
    best_u = min(u, key=u.get) if u else None
    worst_u = max(u, key=u.get) if u else None
    i0 = x.db.franchises.index(t) if t in x.db.franchises else None
    pen = max((k for k in x.save["rosters"].get(i0, []) if x.is_pitcher(k) and x.role(k)[0] != "SP"), key=x.value,
              default=None) if i0 is not None else None
    star = {"bat": bat, "sp": ace, "rp": pen}.get(best_u)
    if best_u and u[best_u] <= 6:
        w_ = words[best_u][0]
        out.append(P("s", f"The {w_} is among the best in baseball" + (f", led by {x.name(star)}." if star else "."),
                     f"Few clubs can match their {w_}" + (f", with {x.name(star)} leading the way." if star else "."),
                     f"It starts with a top-{max(5, u[best_u])} {w_}" + (f" built around {x.name(star)}." if star else "."),
                     f"Their {w_} ranks No. {u[best_u]} in the majors on paper" + (f", led by {x.name(star)}."
                                                                                    if star else ".")))
    elif bat or ace:
        who = [f"{x.name(bat)} in the lineup" if bat else "", f"{x.name(ace)} on the mound" if ace else ""]
        who = [w for w in who if w]
        out.append(P("s", f"Their best bets are {listed(who)}.", f"It leans on {listed(who)}.",
                     f"The core: {listed(who)}.", f"Most of the hope rests on {listed(who)}."))
    if worst_u and u[worst_u] >= n - 7 and worst_u != best_u:
        w_ = words[worst_u]
        out.append(P("w", f"The {w_[0]} is the worry: No. {u[worst_u]} of {n} on paper.",
                     f"The weak spot is the {w_[1]}.", f"Where it could go wrong: the {w_[0]}.",
                     f"The {w_[0]} ranks near the bottom of the majors."))
    # a newcomer (the best player on the roster who was with another big-league club last season)
    i = x.db.franchises.index(t) if t in x.db.franchises else None
    ks = x.save["rosters"].get(i, []) if i is not None else []
    season = int(year)
    new = []
    # (not one who came during last season: he played for them then, or a trade that summer brought him)
    here = {k for k in ks if any(r["year"] == season - 1 and r["team"] == i for r in x.save["history"].get(k, []))}
    for t_ in ((x.save.get("ledger") or {}).get("trades") or []) + x.save.get("trades", []):
        d_ = N.day(t_["day"])
        if d_.year == season - 1 and 4 <= d_.month <= 9:
            here |= {k for sd in t_["sides"] if x.org(sd["team"]) != x.org(t) for k in sd["players"]
                     if any(x.org(o["team"]) == x.org(t) for o in t_["sides"])}
    for k in ks:
        tn = x.tenure(k, season)
        if tn and tn[0] != x.org(t) and k not in here:
            new.append((x.value(k), k, tn[0]))
    if new:
        v_, k, frm = max(new)
        if v_ >= 0.55:
            out.append(P("n", f"New this year: {x.name(k)}, from the {x.club(frm)}.",
                         f"Watch {x.name(k)}, in from the {x.club(frm)}.",
                         f"The key addition is {x.name(k)} ({x.club(frm)}).",
                         f"{x.name(k)}, who came over from the {x.club(frm)}, should help."))
    ex = (extras or {}).get(t, {})
    more = []
    for k, days in sorted(ex.get("hurt", []), key=lambda h: -x.value(h[0]))[:1]:
        wk = max(1, round(days / 7))
        more.append(P("h", f"{x.name(k)} starts the season hurt, out about {N._num(wk)} week{'s' if wk != 1 else ''}.",
                      f"They'll be without {x.name(k)} for the first {N._num(wk)} week{'s' if wk != 1 else ''} or so.",
                      f"An early blow: {x.name(k)} is hurt, out about {N._num(wk)} week{'s' if wk != 1 else ''}."))
    for k in [k_ for k_ in (bat, ace) if k_ is not None][:2]:
        pay_, yrs_ = x.pay(k)
        if yrs_ == 1 and x.service(k) >= N.FREE_AGENT_SEASONS and k in (extras or {}).get("stars", ()):  # (a star)
            more.append(P("c", f"{x.name(k)} is in the last year of his deal.",
                          f"It's a contract year for {x.name(k)}.",
                          f"{x.name(k)} can be a free agent after the season."))
            break
    if ex.get("grade") and ex["grade"][0] in "AD":
        g = ex["grade"]
        more.append(P("g", f"We gave their winter {an(g)} {g}.", f"Their offseason grade: {g}.",
                      f"Our offseason review graded their winter {an(g)} {g}."))
    if ex.get("prospect") and place >= 3:
        k, lvl = ex["prospect"]
        more.append(P("p", f"Help could come from the farm: {x.name(k)}" + (f", at {lvl}." if lvl else "."),
                      f"Keep an eye on top prospect {x.name(k)}" + (f" ({lvl})." if lvl else "."),
                      f"{x.name(k)} is the prospect to watch."))
    if ex.get("last") and place <= 2:
        more.append(P("d", *{"champion": ("They're the defending champions.", "They won it all last season.",
                                          "The champs are back."),
                             "pennant": ("They won the pennant last season.", "They're coming off a pennant.",
                                         "They played in last season's World Series."),
                             "division": ("They won the division last season.", "They're the defending division champs.",
                                          "Last season's division title was theirs.")}[ex["last"]]))
    out += more[:2]  # (two of these at most: the blurb stays short)
    # against last season
    w = p["wins"][str(t)]
    lw = _last_wins(led, year, t, p["length"])
    if lw:
        diff = w - lw[0]
        rec = f"{lw[1]}-{lw[2]}"
        if diff >= 6:
            out.append(P("y", f"We see a big step up from {rec}.", f"After {rec}, they should be much better.",
                         f"That's a jump from last season's {rec}."))
        elif diff <= -6:
            out.append(P("y", f"That's a step back from {rec}.", f"Don't expect a repeat of {rec}.",
                         f"After {rec}, we see a drop."))
        elif place == 1:
            out.append(P("y", f"After {rec}, more of the same should be enough.", f"They went {rec} last season.",
                         f"Last season's {rec} looks repeatable."))
    if not out:
        out.append(P("z", "A middle-of-the-pack roster.", "Not much stands out, good or bad.",
                     "Nothing on paper says they'll surprise."))
    out = " ".join(out)
    for k in {bat, ace, pen} - {None}:  # (his whole name once)
        full = x.name(k)
        at = out.find(full)
        if at >= 0 and full != x.last(k):
            out = out[:at + len(full)] + out[at + len(full):].replace(full, x.last(k))
    return out


def _risers(x, p, year, led):
    """the clubs we see improving the most on last season, and falling back the most"""
    moves = []
    for t, w in p["wins"].items():
        lw = _last_wins(led, year, int(t), p["length"])
        if lw:
            moves.append((w - lw[0], int(t), lw))
    if len(moves) < 4:
        return ""
    moves.sort()
    up, down = moves[-1], moves[0]
    out = []
    if up[0] >= 5:
        out.append(f"The {x.club(up[1])} make the biggest jump in our projection: {p['wins'][str(up[1])]} wins after "
                   f"{up[2][1]}-{up[2][2]} last season.")
    if down[0] <= -5:
        out.append(f"The biggest drop: the {x.club(down[1])}, from {down[2][1]}-{down[2][2]} to "
                   f"{p['wins'][str(down[1])]} wins.")
    return " ".join(out)


# ---- last season's deals, a year on ------------------------------------------------------------------------------------
def season_runs(x, c, k):
    """what a player gave his club this season, in runs over a replacement-level one: a hitter's by his OPS+ and his
    plate appearances, a pitcher's by the runs he kept off the board against a replacement ERA (a quarter over the
    league's). 0 for a season spent in the minors"""
    norms = c.get("norms") or {}
    year = x.stats.get("year")
    total = 0.0
    bt, pt = x.stats["bat"].get(k), x.stats["pit"].get(k)
    if bt and bt.get("ab"):
        norm = norms.get((year, int(x.db.teams.get(bt.team, {}).get(4, 0))))
        op = N.ops_plus(bt, norm)
        pa = bt["ab"] + bt.get("bb", 0) + bt.get("sf", 0)
        if op is not None:
            total += max(0.0, (op - 75) / 100 * pa * 0.11)
    if pt and pt.get("outs"):
        norm = norms.get((year, int(x.db.teams.get(pt.team, {}).get(4, 0))))
        if norm and norm.get("era"):
            total += max(0.0, norm["era"] * 1.25 * pt["outs"] / 27 - pt["er"])
    return total


def revisit_articles(x, c):
    """When a season's over: last season's biggest trades between big-league clubs (League News' archive keeps every
    one), judged by what each side's players did this season. [(article, head, body, score)]"""
    led = x.save.get("ledger") or {}
    if not (x.post or x.final) or not led.get("trades") or not x.stats:
        return []
    year = x.stats.get("year")
    names = led.get("names") or {}
    nm = lambda k: ((led.get("gone") or {}).get(str(k)) or [None])[0] or x.db.name(k) or (x.save.get("names") or {}).get(k) or names.get(str(k)) or "?"
    deals = []
    swaps = collections.Counter(frozenset(k for sd in t_["sides"] for k in sd["players"]) for t_ in led["trades"]
                                if N.day(t_["day"]).year == year - 1)
    for t_ in led["trades"]:
        if N.day(t_["day"]).year != year - 1 or len(t_["sides"]) != 2:
            continue
        if swaps[frozenset(k for sd in t_["sides"] for k in sd["players"])] > 1:
            continue  # (the same players traded back later: nothing to judge)
        if not all(sd["team"] in x.db.franchises for sd in t_["sides"]):
            continue
        val = lambda ks: sum(season_runs(x, c, k) for k in ks)
        a_, b_ = t_["sides"]  # (each side lists the players it gave up)
        got_a, got_b = val(b_["players"]), val(a_["players"])
        if got_a + got_b <= 0:
            continue
        deals.append((got_a + got_b, t_, got_a, got_b))
    if not deals:
        return []
    deals.sort(key=lambda z: -z[0])
    blocks = [("p", pick(f"{year}rv", f"A year on from the {year - 1} trades, here's how the biggest ones look now, by "
                         f"what each side's players did in {year}.",
                         f"Every trade looks different a season later. The {year - 1} deals that mattered most, and who "
                         f"came out ahead in {year}.",
                         f"A season later, here's who came out ahead in the biggest trades of {year - 1}.",
                         f"The {year - 1} trades, judged by {year}: who got the better end of each.",
                         f"Last year's deals, a year on. Some look better, some worse.",
                         f"Hindsight is kinder to some trades than others. The biggest of {year - 1}, judged by {year}."))]
    items, winners = [], collections.Counter()
    for _, t_, got_a, got_b in deals[:6]:
        a_, b_ = t_["sides"]
        A, B = x.club(a_["team"]), x.club(b_["team"])

        def line(k):
            bt, pt = x.stats["bat"].get(k), x.stats["pit"].get(k)
            if x.is_pitcher(k) and pt and pt.get("outs"):
                return f"{nm(k)} ({x.fmt(k, None, pt) or 'barely pitched'})"
            if bt and bt.get("ab"):
                return f"{nm(k)} ({x.fmt(k, bt, None)})"
            return f"{nm(k)} (didn't play in the majors)"
        tilt = (got_a - got_b) / (got_a + got_b)  # (-1 .. 1: each side's share of what the deal produced)
        verdict = (pick(f"{t_['day']}vd", f"Advantage: the {A}.", f"The {A} won this one.", f"So far, the {A} are ahead.",
                        f"The {A} got the better of it.", f"Score this one for the {A}.", f"Edge: the {A}.")
                   if tilt > 0.25 else
                   pick(f"{t_['day']}vd", f"Advantage: the {B}.", f"The {B} won this one.", f"So far, the {B} are ahead.",
                        f"The {B} got the better of it.", f"Score this one for the {B}.", f"Edge: the {B}.")
                   if tilt < -0.25 else pick(f"{t_['day']}vd", "Call it even.", "Too close to call.",
                                            "Neither side can complain.", "It's a wash.", "Both sides got what they needed.",
                                            "Even, more or less."))
        if abs(tilt) > 0.25:
            winners[A if tilt > 0 else B] += 1
        when = f"{N.AP_MONTHS[N.day(t_['day']).month - 1]} {N.day(t_['day']).day}, {year - 1}"
        items.append((f"{A} and {B}, {when}",
                       f"The {A} got " + (listed([line(k) for k in b_["players"]]) or "nothing of note") +
                       f"; the {B} got " + (listed([line(k) for k in a_["players"]]) or "nothing of note") + f". {verdict}"))
    blocks.append(("ol", items))
    head = pick(f"{year}rvh", f"One year later: the {year - 1} trades revisited", f"Looking back at the {year - 1} deals",
                f"Who won the {year - 1} trades?", f"The {year - 1} trades, a year later",
                f"Revisiting last year's deals", f"{year - 1} trades: who came out ahead")
    top = winners.most_common(1)
    body = (f"The {top[0][0]} come out of the {year - 1} deals best." if top else
            f"A year on, the {year - 1} trades look about even.")
    return [(("Revisited", head, "Last season's biggest trades, judged by this season.", x.today, [], [], blocks),
             head, body, N.WEIGHTS["trade"] * 0.9)]


# ---- moves looked back on: the trades that mattered most, and the big free agent deals and extensions -------------
def club_years(x, k, t, first, last):
    """his big-league seasons with club t, first through last: {year: (bat, pit)} (Counters) from the player history"""
    t = x.org(t)
    i = x.db.franchises.index(t) if t in x.db.franchises else None
    out = {}
    if i is None:
        return out
    for r in x.save["history"].get(k, []):
        if r["team"] != i or not first <= r["year"] <= last or not r["stats"]:
            continue
        b, p_ = out.setdefault(r["year"], (collections.Counter(), collections.Counter()))
        (b if r["batter"] else p_).update(r["stats"])
    # (the seasons the history no longer has: the ledger's archived lines)
    arch = ((x.save.get("ledger") or {}).get("lines") or {}).get(str(k)) or {}
    for y_, row in arch.items():
        y_ = int(y_)
        if y_ in out or not first <= y_ <= last:
            continue
        for side, fields in (("b", N.LINE_BAT), ("p", N.LINE_PIT)):
            v_ = row.get(f"{side}{t}")
            if v_:
                b, p_ = out.setdefault(y_, (collections.Counter(), collections.Counter()))
                (b if side == "b" else p_).update(dict(zip(fields, v_)))
    return out


def season_games(x, year):
    """a season's length in games (each club's), from its pitchers' wins in the player history: 162, or 64 ..."""
    memo = x.__dict__.setdefault("_season_games", {})
    arch = (((x.save.get("ledger") or {}).get("seasons") or {}).get(str(year)) or {}).get("length")
    if year not in memo and arch:
        memo[year] = arch
    if year not in memo:
        big = len(x.db.franchises)
        w = sum(r["stats"].get("w", 0) for rs in x.save["history"].values() for r in rs
                if r["year"] == year and r["team"] < big and not r["batter"] and r["stats"])
        memo[year] = max(20, round(2 * w / big)) if w and big else 162
    return memo[year]


def line_runs(x, st, pit, year, t):
    """a season line's runs over a replacement-level player (as season_runs has them), by its OPS+ or ERA+ against
    its league that season; negative for a season worse than that"""
    norm = x.norms.get((year, int(x.db.teams.get(x.org(t), {}).get(4, 0))))
    if not norm or not st:
        return 0.0
    if pit:
        return norm["era"] * 1.25 * st["outs"] / 27 - st["er"] if st.get("outs") and norm.get("era") else 0.0
    if not st.get("ab") or not st.get("tb"):
        return 0.0
    op = N.ops_plus(st, norm)
    return (op - 75) / 100 * (st["ab"] + st.get("bb", 0) + st.get("sf", 0)) * 0.11 if op is not None else 0.0


def tenure(x, k, t, first, last, name_last=False):
    """what he did for club t, first through last: dict(runs, seasons [(year, runs, plus, line)], text ("a 128 OPS+
    with 41 HR over two seasons"), playing (the seasons he played a real part)) or None (never played for them)"""
    pit = x.is_pitcher(k)
    yrs = club_years(x, k, t, first, last)
    rows, tot, lg_, pl_n = [], collections.Counter(), collections.Counter(), 0.0
    for y_ in sorted(yrs):
        st = yrs[y_][1 if pit else 0]
        if not st or not st.get("outs" if pit else "ab"):
            continue
        r_ = line_runs(x, st, pit, y_, t)
        pl = x.plus(st, pit, y_, t)
        norm = x.norms.get((y_, int(x.db.teams.get(x.org(t), {}).get(4, 0))))
        w_ = st["outs"] if pit else st["ab"] + st.get("bb", 0) + st.get("sf", 0)
        if pl is not None and norm:  # (the league's line over the same seasons, weighted by his playing time)
            for key in ("era", "obp", "slg"):
                lg_[key] += norm[key] * w_
            pl_n += w_
        tot.update(st)
        rows.append((y_, r_, pl, st))
    if not rows:
        return None
    n = len(rows)
    over = "" if n == 1 and rows[0][0] == last and not name_last else f" in {rows[0][0]}" if n == 1 else \
        f" over {N._num(n)} seasons"
    norm = {key: v / pl_n for key, v in lg_.items()} if pl_n else None
    plus = (N.era_plus(tot, norm) if pit else N.ops_plus(tot, norm)) if norm else None
    if plus is not None and tot["outs" if pit else "ab"] < (15 if pit else 25):
        plus = None  # (a handful of at-bats or outs: no "-43 OPS+")
    if pit:
        era = 27 * tot["er"] / tot["outs"]
        inn = tot["outs"] // 3
        if tot.get("sv", 0) >= 15:
            text = (f"{tot['sv']} saves with {an(f'{era:.2f}')} {era:.2f} ERA" + (f" ({plus} ERA+)" if plus else "")
                    + over)
        elif tot.get("gs", 0) or tot["outs"] >= 12 * max(tot.get("g", 1), 1):
            text = (f"{an(f'{era:.2f}')} {era:.2f} ERA" + (f" ({plus} ERA+)" if plus else "") +
                    f" and {tot['w']} wins in {inn} innings" + over)
        else:
            text = f"{an(f'{era:.2f}')} {era:.2f} ERA" + (f" ({plus} ERA+)" if plus else "") + \
                   f" in {inn} relief innings" + over
        playing = sum(1 for r in rows if r[3]["outs"] >= (120 if r[3].get("gs", 0) or r[3]["outs"] >= 12 * max(
            r[3].get("g", 1), 1) else 45) * season_games(x, r[0]) / 162)
    else:
        pw_ = ((f"{tot['hr']} HR" if tot["hr"] else "no homers") + f" and {tot['rbi']} RBI" if tot["hr"] or tot["rbi"]
               else "no homers or RBI")
        if tot["ab"] < 25:
            text = f"{N.rate3(tot['h'] / tot['ab'])} in {N._num(tot['ab'])} at-bat{'s' if tot['ab'] != 1 else ''}" + over
        elif plus is not None:
            text = f"{an(plus)} {plus} OPS+ with {pw_}" + over
        else:
            text = f"{N.rate3(tot['h'] / tot['ab'])} with {pw_}" + over
        playing = sum(1 for r in rows if r[3]["ab"] >= 250 * season_games(x, r[0]) / 162)
    return dict(runs=sum(max(0.0, r[1]) for r in rows), net=sum(r[1] for r in rows), seasons=rows, text=text,
                playing=playing, plus=plus)


def club_seasons(x):
    """Every club's archived seasons: {club: {year: dict(w, l, div (won its division), post (made the postseason),
    pennant, champ)}}, from League News' archive (the ledger's seasons)"""
    if "_club_seasons" in x.__dict__:
        return x._club_seasons
    out = collections.defaultdict(dict)
    for y_, v_ in ((x.save.get("ledger") or {}).get("seasons") or {}).items():
        if not str(y_).isdigit() or not v_.get("standings"):
            continue
        y_ = int(y_)
        st = {int(t): r for t, r in v_["standings"].items() if str(t).lstrip("-").isdigit()}
        best = {}
        for t, (w, l, d) in st.items():
            if w + l and (d not in best or w > st[best[d]][0]):
                best[d] = t
        post = {t for sr in v_.get("postseason") or [] for t in (sr["top"], sr["other"])}
        ws = next((sr for sr in v_.get("postseason") or [] if sr["name"] == "World Series"), None)
        for t, (w, l, d) in st.items():
            if not w + l:
                continue
            out[t][y_] = dict(w=w, l=l, div=best.get(d) == t, post=t in post,
                              pennant=bool(ws) and t in (ws["top"], ws["other"]), champ=v_.get("champion") == t)
    x._club_seasons = out
    return out


def _years(ys):
    """[2008, 2009, 2011] -> "2008, 2009 and 2011"; a run of three or more -> "2008 through 2010" """
    ys = sorted(ys)
    if len(ys) >= 3 and ys[-1] - ys[0] == len(ys) - 1:
        return f"{ys[0]} through {ys[-1]}"
    return listed([str(y_) for y_ in ys])


def legacy_note(x, t, ty, last, got, gave_away=None, seed=""):
    """What a move meant to club t over the seasons after it (ty through last), from the archive: the titles,
    pennants and postseason trips the players it got (got: {key: tenure}) were a big part of, or a turnaround it
    came with; or, for a club that gave up the better players (gave_away: theirs, as the other club's tenures), the
    rough stretch that followed. A sentence, or "" """
    cs = club_seasons(x).get(x.org(t)) or club_seasons(x).get(t) or {}
    after = {y_: v_ for y_, v_ in cs.items() if ty <= y_ <= last}
    before = [cs[y_] for y_ in (ty - 1, ty - 2) if y_ in cs]
    C = x.club(t)
    P = lambda tag, *o: pick(f"{seed}{t}{tag}", *o)
    if not after:
        return ""
    big = lambda y_: sum(max(0.0, r_) for v in got.values() if v for (yy, r_, _, _) in v["seasons"] if yy == y_) >= \
        12 * season_games(x, y_) / 162  # (the players it got were a real part of that season)
    if gave_away is None:
        champs = [y_ for y_, v_ in after.items() if v_["champ"] and big(y_)]
        pens = [y_ for y_, v_ in after.items() if v_["pennant"] and not v_["champ"] and big(y_)]
        posts = [y_ for y_, v_ in after.items() if v_["post"] and big(y_)]
        if champs:
            return P("c", f"It helped bring the {C} the {_years(champs)} World Series title" +
                     ("s." if len(champs) > 1 else "."),
                     f"The {C} won it all in {_years(champs)}, and the deal was a big part of it.",
                     f"Without it, the {_years(champs)} championship{'s' if len(champs) > 1 else ''} might not have "
                     "happened.",
                     f"Look at the {C}' {_years(champs)} title team and this deal is all over it." if C.endswith(("s", "Sox"))
                     else f"Look at the {C}'s {_years(champs)} title team and this deal is all over it.",
                     f"The {_years(champs)} championship ran through this trade.",
                     f"It's a big reason the {C} have a {_years(champs)} title.")
        if pens:
            return P("p", f"It was a key piece of the {C}' {_years(pens)} pennant." if C.endswith(("s", "Sox")) else
                     f"It was a key piece of the {C}'s {_years(pens)} pennant.",
                     f"The {C} reached the World Series in {_years(pens)} with a lot of help from it.",
                     f"The {_years(pens)} pennant owes a lot to this deal.", f"It helped carry the {C} to the {_years(pens)} World Series.",
                     f"Without it, the {_years(pens)} pennant run might look different.",
                     f"The {C} might not have won the {_years(pens)} pennant without it.")
        if len(posts) >= 2:
            pre = sum(v_["w"] for v_ in before) / max(1, sum(v_["w"] + v_["l"] for v_ in before)) if before else None
            if pre is not None and pre < 0.5:
                return P("t", f"It came as the {C} were turning things around: from a losing club to the postseason "
                              f"in {_years(posts)}.",
                         f"In hindsight it was a turning point. The {C} had been under .500; they made the postseason "
                         f"in {_years(posts)}.",
                         f"It marked the start of something for the {C}, who went from losing seasons to October "
                         f"in {_years(posts)}.",
                         f"The {C} were a losing club when they made it; by {_years(posts)} they were in the postseason.",
                         f"From there, the {C} climbed into the postseason in {_years(posts)}.",
                         f"It's where the {C}' turnaround began: October in {_years(posts)}.")
            return P("o", f"The {C} made the postseason in {_years(posts)} with it.",
                     f"It helped keep the {C} in October: {_years(posts)}.",
                     f"Postseason trips in {_years(posts)} followed for the {C}.",
                     f"October baseball in {_years(posts)} came with it.", f"The {C} kept making the postseason: {_years(posts)}.",
                     f"It was part of the {C}' postseason runs in {_years(posts)}." if C.endswith(("s", "Sox")) else
                     f"It was part of the {C}'s postseason runs in {_years(posts)}.")
        if len(posts) == 1:
            return P("o", f"It helped get the {C} to the postseason in {posts[0]}.",
                     f"The {C} made it to October in {posts[0]}, with a lot of help from it.",
                     f"It played a part in the {C}' {posts[0]} postseason trip." if C.endswith(("s", "Sox")) else
                     f"It played a part in the {C}'s {posts[0]} postseason trip.",
                     f"The {C} were in October in {posts[0]}, and this deal was part of it.",
                     f"A {posts[0]} postseason trip followed for the {C}.",
                     f"It was part of the push that put the {C} in the {posts[0]} postseason.")
        return ""
    # (the club that gave the better players away: what came after)
    if len(after) < 2 or not before:
        return ""
    w, l = sum(v_["w"] for v_ in after.values()), sum(v_["l"] for v_ in after.values())
    pre = sum(v_["w"] for v_ in before) / max(1, sum(v_["w"] + v_["l"] for v_ in before))
    if w / max(1, w + l) <= pre - 0.05 and not any(v_["post"] for v_ in after.values()):
        since = "since" if last == max(after) else f"from {ty} through {last}"
        return P("r", f"For the {C}, it marked the start of a rough stretch: {w}-{l} {since}, with no postseason.",
                 f"The {C} haven't been the same {since}: {w}-{l} and no October baseball.",
                 f"It's one the {C} would like back. They've gone {w}-{l} {since} and missed the postseason "
                 "every year.",
                 f"In hindsight, it was the beginning of a slide for the {C}: {w}-{l} {since}.",
                 f"Things went downhill for the {C} from there: {w}-{l} {since}.",
                 f"The {C} have struggled ever since: {w}-{l} {since}, no postseason.")
    return ""


def trade_eval(x, t_, last):
    """A two-club trade looked back on through season last: dict(year, sides [dict(team, got {key: tenure}, runs)],
    tilt (-1 .. 1: the first side's share of what it produced, less the second's), total), or None"""
    if len(t_["sides"]) != 2 or not all(sd["team"] in x.db.franchises for sd in t_["sides"]):
        return None
    d_ = N.day(t_["day"])
    ty = d_.year + 1 if d_.month >= 10 else d_.year  # (a winter deal: from the next season on)
    if ty > last:
        return None
    a_, b_ = t_["sides"]  # (each side lists the players it gave up)
    sides = []
    for me, them in ((a_, b_), (b_, a_)):
        got = {k: tenure(x, k, me["team"], ty, last, True) for k in them["players"]}
        sides.append(dict(team=me["team"], got=got, runs=sum(v["runs"] for v in got.values() if v)))
    total = sides[0]["runs"] + sides[1]["runs"]
    return dict(year=ty, sides=sides, total=total, tilt=(sides[0]["runs"] - sides[1]["runs"]) / max(1.0, total))


TRADE_VERDICTS = {
    "big": ("A clear win for the {W}.", "The {W} got the better of this one, and it isn't close.",
            "This one belongs to the {W}.", "Lopsided: the {W} by a wide margin.", "The {W} fleeced the {L} here.",
            "Not much of a contest: the {W} won it going away.", "The {L} came out of this one well behind."),
    "edge": ("Advantage: the {W}.", "The {W} have gotten more out of it.", "The edge goes to the {W}.",
             "It's tilted toward the {W}.", "The {W} come out a little ahead.",
             "Close, but the {W} have the better of it.", "Slight edge to the {W}."),
    "even": ("Both clubs got what they wanted.", "Call it even.", "A rare deal that worked for both sides.",
             "Neither side has much to complain about.", "A fair trade, as it turned out.",
             "Hard to pick a winner.", "It's worked out about the same for both clubs."),
}


def trade_verdict(tilt, A, B, seed, used):
    W, L = (A, B) if tilt > 0 else (B, A)
    opts = TRADE_VERDICTS["big" if abs(tilt) > 0.6 else "edge" if abs(tilt) > 0.25 else "even"]
    opts = tuple(o.format(W=W, L=L) for o in opts)
    i = zlib.crc32(seed.encode()) % len(opts)
    out = next((opts[(i + j) % len(opts)] for j in range(len(opts)) if opts[(i + j) % len(opts)] not in used), opts[i])
    used.add(out)
    return out


def impact_articles(x, c):
    """In the spring: the trades that mattered most, by what each side's players did for their new club through last
    season (League News' archive keeps every trade, and the players' lines with each club): the last few seasons',
    and once the archive goes back far enough, the older ones that shaped the clubs since. Each with the players'
    totals, where they are now, who came out ahead, and what it meant: a title it helped win, a turnaround, or the
    start of a rough stretch for the club that lost it. [(article, head, body, score)]"""
    led = x.save.get("ledger") or {}
    start, early = season_start(x)
    if not start or not early or x.post or not led.get("trades"):
        return []
    year = N.day(start).year
    last = year - 1
    names = led.get("names") or {}
    nm = lambda k: ((led.get("gone") or {}).get(str(k)) or [None])[0] or x.db.name(k) or (x.save.get("names") or {}).get(k) or names.get(str(k)) or "?"
    deals, seen = [], set()
    for t_ in led["trades"]:
        sig = (t_["day"], tuple(sorted(k for sd in t_["sides"] for k in sd["players"])))
        if sig in seen:
            continue
        seen.add(sig)
        ev = trade_eval(x, t_, last)
        if ev and ev["total"] >= 15 * season_games(x, last) / 162:
            deals.append((t_, ev))
    if len(deals) < 2:
        return []
    deals.sort(key=lambda z: -z[1]["total"])
    recent = [d for d in deals if d[1]["year"] >= last - 2][:5]
    older = [d for d in deals if d[1]["year"] < last - 2][:4]
    if len(recent) + len(older) < 2:
        return []
    first_y = min(N.day(d[0]["day"]).year for d in recent + older)
    sd = f"{year}imp"
    span = year - first_y
    intro = (pick(sd, f"Some trades are forgotten by the next spring; others shape a club for years. These are the deals "
                      f"since {first_y} that have moved the needle most, measured by what each side's players gave "
                      f"their new club through {last}.",
                  f"Before a new season starts, a look back at the trades that have mattered most since {first_y}: "
                  "what each club gave up, what it got, and how it's played out.",
                  f"Which trades of recent years really changed things? We added up what every player gave his new "
                  f"club through {last}. These are the ones that stand out.",
                  f"Every spring we look back before we look ahead. These are the trades since {first_y} that left "
                  "the biggest mark.",
                  f"Trade deadlines and winter deals come and go, but a few leave a mark for years. Here are the ones "
                  f"since {first_y} that did.",
                  f"Some deals fade fast; others are still paying off. Here are the trades since {first_y} that mattered "
                  f"most, by what each player gave his new club through {last}."))
    if older:
        intro += " " + pick(sd + "o", f"With {N._num(span) if span < 10 else span} seasons of the dynasty on the books, "
                                      "some of the older deals look very different now.",
                            "We've gone back further this year: a few of the older deals have only grown in "
                            "importance.",
                            "And because the long view matters, we've included the older deals that still shape the "
                            "league.",
                            "Some of the older trades are still paying off, or still hurting, years later.",
                            "Time has changed how a few of the older deals look.")
    blocks = [("p", intro)]
    winners, used, tilted = collections.Counter(), set(), set()

    def who(k, v, t, seed):
        now = x.club_of(k)
        if not v:
            return pick(seed, f"{nm(k)}, who never played for them in the majors",
                        f"{nm(k)}, who never made it to the big club", f"{nm(k)}, who never reached the majors with them",
                        f"{nm(k)}, who never got to the big leagues for them", f"{nm(k)}, a minor leaguer who never came up",
                        f"{nm(k)}, who never played in the majors for them")
        mine = now == x.org(t)
        verb = ("posted" if x.is_pitcher(k) else pick(seed + "v", "put up", "posted", "gave them")) if mine else \
            ("posted" if x.is_pitcher(k) else pick(seed + "v", "put up", "gave them"))
        if v["text"].startswith("."):  # (a few at-bats: "who hit .286 in seven at-bats")
            verb = "hit"
        where = ("" if mine else
                 pick(seed, f" before moving on to the {x.club(now)}", f" before ending up with the {x.club(now)}",
                      f" (he's with the {x.club(now)} now)", f" before going to the {x.club(now)}", f" and is now with the {x.club(now)}",
                      f" until he moved on to the {x.club(now)}") if now else
                 pick(seed, " before dropping out of the majors", " before leaving the big leagues",
                      " (he's out of the majors now)", " before falling out of the majors", " before his big-league days ended",
                      " until he fell out of the big leagues"))
        still = pick(seed + "s", "", " and is still there", "") if mine and v["seasons"] and \
            v["seasons"][0][0] < last else ""
        return f"{nm(k)}, who {verb} {v['text']}{where}{still}"

    def item(t_, ev):
        A_, B_ = ev["sides"]
        A, B = x.club(A_["team"]), x.club(B_["team"])
        d_ = N.day(t_["day"])
        when = f"{N.AP_MONTHS[d_.month - 1]} {d_.day}, {d_.year}"
        seed = f"{t_['day']}{sd}"
        both = lambda cl: cl[0] if len(cl) == 1 else ("; " if len(cl) > 2 else ", ").join(cl[:-1]) + \
            ("; and " if len(cl) > 2 else ", and ") + cl[-1] if cl else \
            "nothing of note"  # (clauses with commas of their own: semicolons between three or more)
        got_a = both([who(k, v, A_["team"], f"{k}{seed}") for k, v in A_["got"].items()])
        got_b = both([who(k, v, B_["team"], f"{k}{seed}") for k, v in B_["got"].items()])
        tilt = ev["tilt"]
        verdict = trade_verdict(tilt, A, B, seed, used)
        if abs(tilt) > 0.25:
            winners[A if tilt > 0 else B] += 1
            tilted.add(A if tilt > 0 else B)
        win_side, lose_side = (A_, B_) if tilt > 0 else (B_, A_)
        note = legacy_note(x, win_side["team"], ev["year"], last, win_side["got"], seed=seed) or \
            (legacy_note(x, lose_side["team"], ev["year"], last, lose_side["got"], win_side["got"], seed=seed)
             if abs(tilt) > 0.4 else "")
        body = pick(seed + "f", f"The {A} got {got_a}. The {B} got {got_b}. {verdict}",
                    f"The {A} came away with {got_a}. In return, the {B} got {got_b}. {verdict}",
                    f"What the {A} got: {got_a}. What the {B} got: {got_b}. {verdict}",
                    f"On one side, the {A} landed {got_a}. On the other, the {B} landed {got_b}. {verdict}",
                    f"The {A} received {got_a}. The {B} received {got_b}. {verdict}",
                    f"Looking at it now, the {A} got {got_a}. The {B} got {got_b}. {verdict}")
        return (f"{A} and {B}, {when}", body + (" " + note if note else ""))

    if recent and older:
        blocks.append(("h", pick(sd + "h1", "The last few seasons", "Recent deals", "Lately", "The recent ones", "Fresh deals", "The last couple of years")))
        blocks.append(("ol", [item(t_, ev) for t_, ev in recent]))
        blocks.append(("h", pick(sd + "h2", "Looking further back", "The long view", "Deals that still echo", "Older deals", "Years later", "From further back")))
        blocks.append(("ol", [item(t_, ev) for t_, ev in older]))
    else:
        blocks.append(("ol", [item(t_, ev) for t_, ev in recent + older]))
    top = winners.most_common(1)
    yrs = N._num(min(span, 3)) if not older else None
    head = pick(sd + "h", f"The trades that shaped the last {yrs} seasons" if yrs and yrs != "one" else "The trades that shaped the league",
                "The most important trades of recent years", "Trades that changed the league, revisited",
                f"Spring look-back: the deals that mattered since {first_y}", "Winners and losers: the deals that "
                "mattered most", f"The biggest trades since {first_y}, and who won them")
    body = (pick(sd + "b", f"The {top[0][0]} have done the best on the trade market lately.",
                 f"Looking back on the biggest trades since {first_y}, the {top[0][0]} come out on top.",
                 f"No club has dealt better than the {top[0][0]}.",
                 f"The {top[0][0]} have won more trades than anyone.", f"When it comes to trades, the {top[0][0]} lead the way.",
                 f"The best trader of the bunch: the {top[0][0]}.")
            if top and top[0][1] >= 2 else
            pick(sd + "b", f"The biggest trades since {first_y}, and how they've played out.",
                 f"Which deals since {first_y} mattered most, and who won them.",
                 f"A look back at the trades that left a mark since {first_y}.",
                 f"The deals that shaped the league since {first_y}.", f"Since {first_y}, the trades that mattered.",
                 f"Winners and losers of the trade market since {first_y}."))
    teams = [x.org(sd_["team"]) for t_, _ in (recent + older)[:3] for sd_ in t_["sides"]]
    return [(("Revisited", head, "The trades that mattered most, and who won them.", start, teams, [], blocks), head,
             body, N.WEIGHTS["trade"] * 0.8)]


DEAL_VERDICTS = {
    "good": ("A bargain.", "Money well spent.", "They're getting more than they're paying for.",
             "Worth every penny so far.", "That's a deal that's paying off.", "As good as they could have hoped.",
             "The {T} would sign that one again in a heartbeat.", "A smart bet that's paid off."),
    "fair": ("About what they paid for.", "Fair value.", "Roughly what they bargained for.",
             "No complaints: he's earned it.", "Right on the money.", "Pretty much what they paid for.",
             "The {T} have gotten their money's worth.", "It's held up its end."),
    "short": ("It hasn't quite paid off yet.", "Not quite what they paid for.", "They'd hoped for more for the money.",
              "A bit short of what the price called for.", "Decent, but not at that price.",
              "The {T} are paying for a little more than they're getting."),
    "bad": ("It's been a costly miss.", "It hasn't worked out.", "One they'd like to have back.",
            "The money hasn't bought much.", "A deal the {T} would rather forget.",
            "It's become one of the league's worst contracts.", "Expensive, and not much to show for it."),
    "hurt": ("He hasn't been able to give them a full season yet.", "It's been hard to judge: he's barely played.",
             "Injuries or a lack of playing time have kept it from being much of a deal so far.",
             "Too little playing time to tell."),
}
FINAL_VERDICTS = {
    "good": ("All told, a deal that paid off.", "In the end, money well spent.", "A success, start to finish.",
             "The {T} got their money's worth and then some."),
    "fair": ("In the end, about what they paid for.", "All told, a fair deal.", "It did what it was meant to do."),
    "short": ("In the end, not quite worth the price.", "All told, a little short of what they paid for."),
    "bad": ("In the end, a costly miss.", "All told, one the {T} would like back.", "It never worked out."),
    "hurt": ("In the end, he hardly played under it.",),
}


def deal_review_articles(x, c):
    """When a season's over: the biggest recent deals (free agent signings, re-signings and extensions, from the
    ledger's contracts: those running this season or just ended), judged by what each player has given the club
    that signed him, against what it pays him; with where League News' free agent board had him going and for how
    much, the postseason runs on his watch, and a final word on a deal that's over. [(article, head, body, score)]"""
    led = x.save.get("ledger") or {}
    if not (x.post or x.final) or not led.get("contracts") or not x.stats:
        return []
    year = x.stats.get("year")
    names = led.get("names") or {}
    nm = lambda k: ((led.get("gone") or {}).get(str(k)) or [None])[0] or x.db.name(k) or (x.save.get("names") or {}).get(k) or names.get(str(k)) or "?"
    # (a deal's verdict: how the runs he gives a season rank among the league's this season, against how his pay
    # ranks among every big-leaguer under contract)
    pays = sorted(p_ for k, (p_, y_) in (x.save.get("contracts") or {}).items() if y_ and x.club_of(k))
    runs_all = sorted(season_runs(x, c, k) for k in set(x.stats["bat"]) | set(x.stats["pit"])
                      if (x.stats["bat"].get(k) or {}).get("ab", 0) >= 150 * season_games(x, year) / 162 or
                      (x.stats["pit"].get(k) or {}).get("outs", 0) >= 90 * season_games(x, year) / 162)
    if not pays or len(runs_all) < 50:
        return []
    rank = lambda xs, v: bisect.bisect_left(xs, v) / len(xs)
    rows = []
    for ks, deals in led["contracts"].items():
        for d in deals:
            if d.get("kind") not in ("signed", "re-signed", "extended") or d["years"] < 2:
                continue
            first = d["season"] + (1 if d.get("live") else 0)  # (an extension signed in a season: from the next)
            end = d["season"] + d["years"] - 1
            if not first <= year <= end:  # (running this season, or ending with it)
                continue
            k = int(ks)
            v = tenure(x, k, d["team"], first, year)
            if not v:
                continue
            seasons = year - first + 1
            per = v["net"] / seasons
            rows.append(dict(k=k, d=d, first=first, end=end, v=v, seasons=seasons, money=d["pay"] * d["years"],
                             gap=rank(runs_all, per) - rank(pays, d["pay"]), top=rank(runs_all, per) >= 0.9))
    rows = [r for r in rows if r["d"]["pay"] >= pays[int(len(pays) * 0.8)] or
            x.org(r["d"]["team"]) == c.get("user")]
    newest = {}  # (a player with two deals running, the first replaced early: the newer one)
    for r in rows:
        if r["k"] not in newest or r["d"]["day"] >= newest[r["k"]]["d"]["day"]:
            newest[r["k"]] = r
    rows = list(newest.values())
    if len(rows) < 3:
        return []
    rows.sort(key=lambda r: -r["money"])
    rows = rows[:8]
    sd = f"{year}drv"
    blocks = [("p", pick(sd, f"Big contracts are bets on the future. Here's how the largest deals on the books look after "
                             f"{year}: what each club is paying and what it's getting back.",
                         "Every winter brings a few big contracts. Here's how the biggest running ones are working out "
                         "for the clubs that signed them.",
                         f"Which of the big deals have paid off? We looked at the largest signings and extensions on the "
                         f"books and what each player has given back through {year}.",
                         f"Another season in the books means another look at the money. Here's who has earned his "
                         f"contract and who hasn't, through {year}.",
                         f"The biggest contracts in the game, checked against what they've produced through {year}.",
                         f"Big money, big expectations. Here's how the largest contracts on the books stack up through {year}."))]
    items, used, good, bad = [], set(), [], []
    cs_all = club_seasons(x)
    for r in rows:
        k, d, v = r["k"], r["d"], r["v"]
        T = x.club(d["team"])
        seed = f"{k}{d['season']}{sd}"
        P = lambda tag, *o: pick(seed + tag, *o)
        n, pay, yrs = r["seasons"], N.money(d["pay"]), d["years"]
        terms = (P("t", f"one year at {pay}", f"a one-year deal at {pay}", f"one season, {pay}", f"a single year at {pay}", f"{pay} for one year",
                    f"a one-year, {pay} contract") if yrs == 1 else
                 P("t", f"{N._num(yrs)} years at {pay} a season", f"{N._num(yrs)} years and {pay} a year",
                   f"{pay} a year for {N._num(yrs)} years", f"{N._num(yrs)} years, {pay} each", f"{an(N._num(yrs))} {N._num(yrs)}-year deal at {pay} a season",
                   f"{pay} a season over {N._num(yrs)} years"))
        how = {"signed": P("k", f"Signed as a free agent before {r['first']}: {terms}.",
                           f"The {T} signed him away as a free agent for {r['first']}, {terms}.",
                           f"A free agent signing for {r['first']}: {terms}.",
                           f"He came over as a free agent before {r['first']}, for {terms}.",
                           f"He joined the {T} as a free agent for {r['first']}: {terms}.",
                           f"The {T} won the bidding before {r['first']}: {terms}."),
               "re-signed": P("k", f"Re-signed before {r['first']} rather than let him walk: {terms}.",
                              f"Kept from free agency before {r['first']}: {terms}.",
                              f"The {T} brought him back for {r['first']}: {terms}.",
                              f"The {T} kept him off the market before {r['first']}, for {terms}.",
                              f"Before {r['first']}, the {T} re-signed him: {terms}.",
                              f"Rather than lose him, the {T} paid him before {r['first']}: {terms}."),
               "extended": P("k", "Extended " + (f"during the {d['season']} season" if d.get("live") else
                                                 f"before {r['first']}") + f": {terms}.",
                             "An extension " + (f"signed in {d['season']}" if d.get("live") else
                                                f"signed before {r['first']}") + f", {terms}.",
                             f"The {T} locked him up " + (f"during the {d['season']} season" if d.get("live") else
                                                          f"before {r['first']}") + f": {terms}.",
                             f"He signed an extension " + (f"during the {d['season']} season" if d.get("live") else
                                                           f"before {r['first']}") + f": {terms}.",
                             f"The {T} extended him " + (f"during the {d['season']} season" if d.get("live") else
                                                         f"before {r['first']}") + f", {terms}.",
                             f"Extension " + (f"({d['season']} season)" if d.get("live") else f"(before {r['first']})")
                             + f": {terms}.")}[d["kind"]]
        over = r["end"] == year
        if over:
            done = P("s", f"Over the life of it: {v['text']}.", f"All told, he gave them {v['text']}.",
                     f"The final tally: {v['text']}.", f"Start to finish, he gave them {v['text']}.", f"In all: {v['text']}.",
                     f"By the end of it: {v['text']}.")
        elif n > 1:
            done = P("s", f"He's given them {v['text']}.", f"So far: {v['text']}.",
                     f"What they've gotten: {v['text']}.", f"Through {year}: {v['text']}.", f"The return so far: {v['text']}.", f"To date: {v['text']}.")
        else:
            done = P("s", f"Year one: {v['text']}.", f"In the first year of it, {v['text']}.",
                     f"His first season under it: {v['text']}.", f"First returns: {v['text']}.", f"Season one: {v['text']}.", f"The first year's numbers: {v['text']}.")
        g = r["gap"]
        if v["playing"] == 0 and g < 0:
            tier = "hurt"
        elif g >= 0.15 or r["top"]:  # (one of the league's best: worth top money)
            tier = "good"
            good.append(nm(k))
        elif g >= -0.15:
            tier = "fair"
        elif g >= -0.4:
            tier = "short"
            bad.append(nm(k))
        else:
            tier = "bad"
            bad.append(nm(k))
        opts = tuple(o.format(T=T) for o in (FINAL_VERDICTS if over else DEAL_VERDICTS)[tier])
        i = zlib.crc32((seed + "v").encode()) % len(opts)
        verdict = next((opts[(i + j) % len(opts)] for j in range(len(opts)) if opts[(i + j) % len(opts)] not in used),
                       opts[i])
        used.add(verdict)
        # (the club's Octobers on his watch, from the archive)
        cs = cs_all.get(x.org(d["team"])) or {}
        mine = {y_: cs[y_] for y_ in range(r["first"], year + 1) if y_ in cs}
        oct_ = ""
        champs = [y_ for y_, s_ in mine.items() if s_["champ"]]
        posts = [y_ for y_, s_ in mine.items() if s_["post"]]
        if champs:
            oct_ = P("o", f" And there's a ring: the {T} won it all in {_years(champs)}.",
                     f" The {T} won the World Series in {_years(champs)} with him.", f" He's a champion with them: {_years(champs)}.",
                     f" He was part of the {T}' {_years(champs)} title team." if T.endswith(("s", "Sox")) else f" He was part of the {T}'s {_years(champs)} title team.",
                     f" It came with a ring: {_years(champs)}.", f" The {T} won it all with him in {_years(champs)}.")
        elif posts and len(posts) >= 2:
            oct_ = P("o", f" The {T} have made the postseason in {_years(posts)} with him.",
                     f" With him, the {T} have been to October in {_years(posts)}.", f" He's helped them to the postseason in {_years(posts)}.",
                     f" October trips with him: {_years(posts)}.", f" The {T} have played in October with him in {_years(posts)}.",
                     f" He's been part of postseason clubs in {_years(posts)}.")
        rest = ""
        now = x.club_of(k)
        if now != x.org(d["team"]):
            rest = (P("n", f" The {T} have already moved on: he's with the {x.club(now)} now.",
                      f" He's no longer with the {T}; the {x.club(now)} have him now.",
                      f" He's since gone to the {x.club(now)}.", f" He plays for the {x.club(now)} now.",
                      f" The {x.club(now)} have him now.", f" These days he's with the {x.club(now)}.") if now else
                    P("n", " He's no longer on a big-league roster.", " He's out of the majors now.", " He's not in the big leagues anymore.",
                      " He's out of the big leagues.", " He's no longer a big-leaguer.", " He's dropped out of the majors."))
        elif r["end"] > year:
            left = r["end"] - year
            rest = P("e", f" It runs through {r['end']}.", f" {cap(N._num(left))} more season{'s' if left > 1 else ''} "
                     "to go.", f" They have him through {r['end']}.",
                     f" There are {N._num(left)} more years on it." if left > 1 else " There's one more year on it.",
                     f" It's not over until {r['end']}.", f" The commitment runs through {r['end']}.")
        else:
            rest = P("e", " The deal is up, and he can become a free agent.", " Now he's headed for free agency.",
                     " It's over now: he can test the market.", " That's the last of it; free agency is next.",
                     " It ends here, and he can leave.", " Now it's up to the market.", " His deal has run out.")
        board = (led.get("fa_picks") or {}).get(str(r["first"] - 1), {}).get(str(k)) \
            if d["kind"] in ("signed", "re-signed") else None
        proj = ""
        if board and board.get("proj"):
            py, pp = board["proj"]
            yw = "one year" if py == 1 else f"{N._num(py)} years"
            proj = P("p", f" We'd projected {yw} at {N.money(pp)}.",
                     f" Our board had him at {yw} and {N.money(pp)} a season.",
                     f" (We had him down for {yw} at {N.money(pp)}.)",
                     f" Our projection: {yw}, {N.money(pp)} a year.", f" The board's projection: {yw} at {N.money(pp)}.",
                     f" Our number for him was {yw} at {N.money(pp)}.")
        items.append((f"{nm(k)}, {T}" + (P("x", " (final year)", " (deal over)") if over else ""),
                      f"{how}{proj} {done} {verdict}{oct_}{rest}"))
    blocks.append(("ol", items))
    head = pick(sd + "h", "Money well spent? The big deals, revisited", f"How the big contracts look after {year}",
                "Grading the biggest signings and extensions", "Paying off, or not: the big deals a season on",
                "Earning it? The biggest contracts, checked", f"The {year} contract report card")
    body = (f"{listed(good[:2])} {'has' if len(good[:2]) == 1 else 'have'} been worth the money; "
            f"{listed(bad[:2])} not so much." if good and bad else
            f"{listed(good[:2])} {'leads' if len(good[:2]) == 1 else 'lead'} the list of deals paying off." if good else
            f"Few of the big recent deals have paid off yet, {listed(bad[:2])} among them." if bad else
            "The biggest contracts on the books, and how they're working out.")
    return [(("Revisited", head, "The largest signings and extensions on the books, judged by what they've produced.",
              x.today, [x.org(r["d"]["team"]) for r in rows[:4]], [r["k"] for r in rows[:4]], blocks), head, body,
             N.WEIGHTS["trade"] * 0.8)]


def club_moves(x, c):
    """Each club's defining moves, for its team page: {club index: [dict(day, text, net)]}, the archived trades that
    helped it most and hurt it most (what it got less what it gave, through last season or this one when it's over),
    with what each meant (legacy_note); a few a club, best first, then the worst"""
    led = x.save.get("ledger") or {}
    if not led.get("trades"):
        return {}
    last = x.year if x.final or x.post else x.year - 1
    names = led.get("names") or {}
    nm = lambda k: ((led.get("gone") or {}).get(str(k)) or [None])[0] or x.db.name(k) or (x.save.get("names") or {}).get(k) or names.get(str(k)) or "?"
    per = collections.defaultdict(list)
    seen = set()
    floor = 10 * season_games(x, last) / 162
    for t_ in led["trades"]:
        sig = (t_["day"], tuple(sorted(k for sd in t_["sides"] for k in sd["players"])))
        if sig in seen:
            continue
        seen.add(sig)
        ev = trade_eval(x, t_, last)
        if not ev or ev["total"] < floor:
            continue
        d_ = N.day(t_["day"])
        for i_, me in enumerate(ev["sides"]):
            them = ev["sides"][1 - i_]
            net = me["runs"] - them["runs"]
            if abs(net) < floor:
                continue
            seed = f"{t_['day']}{me['team']}cm"
            got = listed([nm(k) for k in me["got"]])
            gave = listed([nm(k) for k in them["got"]])
            O = x.club(them["team"])
            if net > 0:
                text = pick(seed, f"Got {got} from the {O} for {gave}.", f"Landed {got} from the {O}, giving up "
                                  f"{gave}.", f"Traded {gave} to the {O} for {got}.", f"Acquired {got} from the {O}; {gave} went the other way.",
                                  f"Brought in {got} from the {O} for {gave}.", f"Picked up {got} from the {O} for {gave}.")
                note = legacy_note(x, me["team"], ev["year"], last, me["got"], seed=seed)
            else:
                text = pick(seed, f"Sent {gave} to the {O} for {got}.", f"Gave up {gave} to get {got} from the {O}.",
                            f"Dealt {gave} to the {O}; got {got} back.", f"Moved {gave} to the {O} in exchange for {got}.",
                            f"Traded away {gave}; the {O} sent {got}.", f"Parted with {gave}, getting {got} from the {O}.")
                note = legacy_note(x, me["team"], ev["year"], last, me["got"], them["got"], seed=seed)
            idx = x.db.franchises.index(x.org(me["team"])) if x.org(me["team"]) in x.db.franchises else None
            if idx is not None:
                per[idx].append(dict(day=t_["day"], date=f"{N.AP_MONTHS[d_.month - 1]} {d_.day}, {d_.year}",
                                     text=text + (" " + note if note else ""), net=round(net, 1), good=net > 0))
    out = {}
    for idx, ms in per.items():
        best = sorted((m for m in ms if m["good"]), key=lambda m: -m["net"])[:3]
        worst = sorted((m for m in ms if not m["good"]), key=lambda m: m["net"])[:2]
        if best or worst:
            out[idx] = best + worst
    return out


# ---- unhappy players -------------------------------------------------------------------------------------------------
# The game's Current Contract screen says how each player feels about his playing time ("He is not at all happy with
# his amount of playing time"). It's the role part of his happiness: the status he expects (the save's f32) against
# the role his playing time earns (news05.role_check, the game's rule: FORMAT_NOTES "Player mood"). League News
# tells the worst cases only, a role score of 0 (the game's "not at all happy" and "really unhappy"), for players good
# enough to be a story. One story a week across the league at most, one a season for a player; kept in the ledger
# (led["moods"]) so later stories (a trade, a new contract, a big game) can call back to it.
# What his status says he came in expecting (a sentence's end: "He expected to ...")
EXPECTS = {"Indispensable": "be a fixture in the lineup", "Everyday": "be a regular",
           "Situational": "play a few times a week", "Backup": "get the odd start",
           "Ace": "front the rotation", "Starter": "be in the rotation", "Spot Starter": "make spot starts",
           "Closer": "close games", "Relief": "pitch regularly out of the bullpen"}
MOOD_QUOTES_BAT = (
    ('"I\'m not happy with the amount of time I\'m playing," {L} said. "I want to be in the lineup every day."'),
    ('"I feel like I\'m not playing as much as I was told I would," {L} said. "That\'s hard."'),
    ('"I\'m not going to lie, it\'s been frustrating," {L} said. "I know I can help this club if I\'m out there."'),
    ('"Right now I\'m not getting the at-bats," {L} said. "All I want is a chance to play."'),
    ('"You can\'t get into a rhythm sitting on the bench," {L} said. "I just want to play."'),
    ('"I\'m a competitor. I want to be out there," {L} said. "It\'s not easy watching."'),
    ('"I feel like I\'ve earned a chance," {L} said. "I\'m ready whenever they want me."'),
    ('"I\'m not going to complain every day, but I want to play," {L} said. "That\'s no secret."'))
MOOD_QUOTES_PEN = (
    ('"I want the ball," {L} said. "I\'m not getting the innings I expected."'),
    ('"It\'s hard sitting out there night after night," {L} said. "I want to pitch."'),
    ('"I\'m not happy with how much I\'m pitching," {L} said. "I feel like I can help."'),
    ('"You want to be out there when it matters," {L} said. "Right now I\'m not."'),
    ('"My arm feels great. I just need the innings," {L} said.'),
    ('"It\'s tough to stay sharp when you go a week without pitching," {L} said. "I want to help this team."'))


def clubhouse_line(x, seed, user=None):
    """The power rankings' word on team chemistry (news05.chemistry, the game's): the happiest and unhappiest
    clubhouses, and yours with what it's worth in your games. "" before 15 games or without the save's moods."""
    try:
        cm = N.club_moods(x.save, N.playing_time_marks(x.db.root))
    except Exception:
        return ""
    ch = {x.db.franchises[i]: c for i, (c, _) in cm.items() if i < len(x.db.franchises) and
          x.stats and x.stats["games"].get(x.db.franchises[i], 0) >= 15}
    if len(ch) < 10:
        return ""
    best = max(ch, key=lambda t: (ch[t], t))
    worst = min(ch, key=lambda t: (ch[t], t))
    out = pick(seed + "ch", f"The happiest clubhouse belongs to the {x.club(best)} (team chemistry about {ch[best]}); "
                            f"the unhappiest, to the {x.club(worst)} ({ch[worst]}).",
               f"Best team chemistry: the {x.club(best)}, about {ch[best]}. Worst: the {x.club(worst)}, about "
               f"{ch[worst]}.",
               f"The {x.club(best)} have the league's best team chemistry (about {ch[best]}); the {x.club(worst)} "
               f"have the worst ({ch[worst]}).")
    if user in ch and user not in (best, worst) and N.chemistry_effect(x.db.root):
        eff = (ch[user] - 50) / 50 * N.chemistry_effect(x.db.root)
        out += " " + pick(seed + "cu", f"{N._cap(x.poss(user))} chemistry is about {ch[user]}, right in the middle: no help and no harm.",
                          f"The {x.club(user)} are at about {ch[user]}, which doesn't move their ratings.") \
            if abs(eff) < 0.05 else " " + pick(seed + "cu", f"{N._cap(x.poss(user))} chemistry is about {ch[user]}, worth {eff:+.1f}% to their "
                                       f"ratings in every game they play.",
                          f"The {x.club(user)} are at about {ch[user]}: {eff:+.1f}% to their ratings in every game.")
    return out


def deal_articles(x, c):
    """A story for a good player unhappy with his contract, the game's reading of it (the deal he signed: paid at
    or under the least he'd take, news05.player_mood's deal), and unhappy overall: at most one a month across the
    league, one a season for a player; kept in the ledger (led["deal_moods"]). [(article, head, body, score)]"""
    led = x.save.get("ledger")
    if led is None or not x.stats or x.stats.get("last_season") or x.post or x.final or not x.today:
        return []
    seen = led.setdefault("deal_moods", {})
    out = []
    for ks, m in seen.items():  # (the week's story, as told)
        if m.get("season") == x.year and 0 <= x.today - m["day"] <= 7 and m.get("art"):
            a = m["art"]
            out.append(((a[0], a[1], a[2], m["day"], [m["team"]], [int(ks)], [tuple(b) for b in a[3]]), a[1], a[4],
                        N.WEIGHTS["trade"] * 0.7))
    if any(m.get("season") == x.year and 0 <= x.today - m["day"] < 30 for m in seen.values()):
        return out
    try:
        cm = N.club_moods(x.save, N.playing_time_marks(x.db.root))
    except Exception:
        return out
    cands = []
    for i, (_, moods) in cm.items():
        if i >= len(x.db.franchises):
            continue
        t = x.db.franchises[i]
        if x.stats["games"].get(t, 0) < 20:
            continue
        for k, md in moods.items():
            if str(k) in seen and seen[str(k)].get("season") == x.year:
                continue
            pay_ok, years_ok, _ = md["deal"]
            if pay_ok != 0 or md["parts"]["contract"] > 10 or md["happy"] > 45 or x.pay(k)[0] <= 500_000 or \
                    x.service(k) < 3:
                continue  # (a young player at the minimum: what everyone his age makes, not a grievance)
            v = x.value(k)
            if v >= 0.55:
                cands.append((v, k, t, md))
    if not cands:
        return out
    v, k, t, md = max(cands, key=lambda z: (z[0], z[1]))
    seed = f"{k}{x.year}deal"
    P = lambda tag, *o: pick(seed + tag, *o)
    nm, L, club, full = x.name(k), x.last(k), x.club(t), x.full(t)
    pay, years = x.pay(k)
    head = P("h", f"{L} unhappy with his contract", f"{L} wants a better deal", f"{L} not happy with his pay",
             f"Contract trouble: {L} wants more", f"{L} and the {club}: a contract that doesn't sit well")
    lede = P("l", f"{nm} isn't happy with his contract.", f"{nm} wants a better deal from the {full}.",
             f"The {full} have a contract problem: {nm} isn't happy with his.",
             f"{nm} feels underpaid.")
    facts = P("f", "He signed for the least he was willing to take",
              "When he signed, he settled for the least he'd accept",
              "When he signed, the money was at the bottom of what he'd accept") + (
        "." + (P("y", " The deal is also shorter than he wanted.", " He didn't get the years he asked for, either.")
               if years_ok == 0 else ""))
    line = x.line(k, suffix=False)
    did = f"He {verb_line(x, k, line, present=True)}.".replace("He is ", "He's ") if line else ""
    nxt = P("o", "A raise or an extension would go a long way.", f"An extension could settle it for the {club}.",
            f"Whether the {club} do anything about it is up to them.", "It's one for the front office.")
    ctl = x.control_text(k)
    blocks = [("p", lede + " " + facts), ("p", " ".join(z for z in (did, ctl, nxt) if z))]
    dek = P("d", "He feels underpaid.", "His deal doesn't sit well with him.", "A contract that rankles.")
    seen[str(k)] = dict(season=x.year, day=x.today, team=t,
                        art=["Clubhouse", head, dek, [list(b) for b in blocks], lede])
    led["dirty"] = True
    out.append((("Clubhouse", head, dek, x.today, [t], [k], blocks), head, lede, N.WEIGHTS["trade"] * 0.7))
    return out


def mood_of(x, k, team=None, within=None):
    """the ledger's note that a player said he was unhappy with his playing time (this season or last; with this club
    when team is given; in the last `within` days), or None"""
    m = ((x.save.get("ledger") or {}).get("moods") or {}).get(str(k))
    if not m or m.get("season", 0) < x.year - 1:
        return None
    if team is not None and x.org(m.get("team")) != x.org(team):
        return None
    if within is not None and x.today and x.today - m["day"] > within:
        return None
    return m


def mood_articles(x, c):
    """A story for a player unhappy with his playing time, from the extreme cases only (see above): new ones at most
    once a week, each kept a week as a story. [(article, head, body, score)]"""
    led = x.save.get("ledger")
    if led is None or not x.stats or x.stats.get("last_season") or x.post or x.final or not x.today:
        return []
    moods = led.setdefault("moods", {})
    out = []
    for ks, m in moods.items():  # (the week's stories, as told)
        if m.get("season") == x.year and 0 <= x.today - m["day"] <= 7 and m.get("art"):
            a = m["art"]
            out.append(((a[0], a[1], a[2], m["day"], [m["team"]], [int(ks)], [tuple(b) for b in a[3]]), a[1], a[4],
                        N.WEIGHTS["trade"] * 0.8))
    if any(m.get("season") == x.year and 0 <= x.today - m["day"] < 7 for m in moods.values()):
        return out  # (one a week, league-wide)
    hurt_now = {h["player"] for h in x.save.get("hurt", [])}
    hurt_year = {h_["player"] for h_ in ((led.get("seasons") or {}).get(str(x.year)) or {}).get("injuries", [])}
    g_ = dict(day=x.today)
    moved = {m_["player"] for m_ in x.save.get("moves") or [] if x.today - m_["day"] <= 30}  # (a call-up: not yet)
    cands = []
    marks = N.playing_time_marks(x.db.root)
    status = x.save.get("status") or {}
    for i, ks in x.save["rosters"].items():
        if i >= len(x.db.franchises):
            continue
        t = x.db.franchises[i]
        G = x.stats["games"].get(t, 0)
        if G < 20 or not any(not q["played"] and t in (q["home"], q["away"]) for q in x.save["games"]):
            continue  # (too early, or the club's season is over)
        rot = set(((x.save.get("clubs") or {}).get(i) or {}).get("roles", {}).get("SP", []))
        for k in ks:
            m = moods.get(str(k))
            if m and m.get("season") == x.year or k in hurt_now or k in hurt_year or k in moved or \
                    moved_this_year(x, g_, k) or k not in status:
                continue
            if x.service(k) < 1 and x.age(k) and x.age(k) < 24:
                continue  # (a rookie learning in a part-time role: not a story)
            pit = x.is_pitcher(k)
            st = x.stats["pit" if pit else "bat"].get(k)
            if st is not None and st.team != t:
                continue  # (traded this season: his numbers are split)
            line_ = dict(st or {})
            if pit:  # (his starts and blown saves: the season table's)
                line_["gs"], line_["bs"] = (x.save.get("pitch_now") or {}).get(k, (None, 0))
            rc = N.role_check(status[k], pit, G, line_, k in rot, *marks)
            v = x.value(k)
            if rc["score"] > 0 or v < (0.4 if pit else 0.5):
                continue  # (the game's worst cases only, and a player good enough to be a story)
            use = (st or {}).get("outs", 0) / 3 / G if pit else (st or {}).get("ab", 0) / G
            top = (status[k] % (5 if pit else 4)) <= 1  # (an Indispensable or Everyday hitter, an Ace or Starter)
            cands.append((v * (1.3 if top else 1.0), k, t, "pen" if pit else "bat", use))
    if not cands:
        return out
    sev, k, t, kind, use = max(cands)
    seed = f"{k}{x.year}mood"
    P = lambda tag, *o: pick(seed + tag, *o)
    nm, L, club, full = x.name(k), x.last(k), x.club(t), x.full(t)
    G = x.stats["games"].get(t, 0)
    told_ = " ".join(str(m["art"]) for m in moods.values() if m.get("season") == x.year and m.get("art"))
    unsaid = lambda qs: [q for q in qs if q.split('"')[1].replace("\\'", "'") not in told_.replace("\\'", "'")] or qs
    if kind == "bat":
        st = x.stats["bat"].get(k) or collections.Counter()  # (none: he hasn't batted)
        ab_, g_n = st.get("ab", 0), st.get("g", 0)
        head = P("h", f"{L} unhappy with his playing time", f"{L} wants more at-bats with the {club}",
                 f"Frustrated {L} wants to play every day", f"{L} on his role: he wants more",
                 f"{L} wants a bigger role in {x.city(t)}" if not x.city(t).startswith("the ") else
                 f"{L} wants a bigger role with the {club}",
                 f"{L} speaks up about his playing time")
        lede = P("l", f"{nm} isn't happy with how much he's playing.",
                 f"{nm} wants a bigger role with the {full}, and he isn't hiding it.",
                 f"{nm} has made it known: he wants to play more.",
                 f"{nm} is tired of watching from the bench.",
                 f"The {full} have a player who wants more at-bats: {nm}.",
                 f"{nm} wants more playing time, and he's saying so.")
        regular = "an everyday catcher gets well over three" if x.db.pos(k) == "C" else \
            "an everyday player gets close to four"
        facts = P("f", f"He has {ab_} at-bats in {x.poss(t)} {G} games, about {round(use, 1)} a game; {regular}.",
                  f"He's gotten {ab_} at-bats in {G} games, and he's appeared in just {g_n} of them.",
                  f"In {x.poss(t)} {G} games he's been to the plate for {ab_} at-bats, a part-time player's share.",
                  f"He's played in {g_n} of {x.poss(t)} {G} games, with {ab_} at-bats.",
                  f"Just {ab_} at-bats in {G} games: that's his share so far.",
                  f"He has just {ab_} at-bats over {x.poss(t)} {G} games.") if ab_ else \
            P("f0", f"He hasn't had an at-bat in {x.poss(t)} {G} games.",
              f"{G} games in, he's still waiting for his first at-bat.",
              f"The {club} have played {G} games, and he hasn't batted in one.")
        quote = P("q", *unsaid(MOOD_QUOTES_BAT)).replace("{L}", L)
        role_ = x.role(k)[0]
        ahead = sorted((q for q in x.save["rosters"][x.db.franchises.index(t)] if q != k and not x.is_pitcher(q)
                        and x.role(q)[0] == role_ and (x.stats["bat"].get(q) or {}).get("ab", 0) > st.get("ab", 0)),
                       key=lambda q: -(x.stats["bat"].get(q) or {}).get("ab", 0))
        why = ""
        if ahead:
            q = ahead[0]
            spot = POS_PLACE_WORD.get(role_, "his position")
            sl = x.short_line(q)
            at_ = "in" if spot.endswith("field") else "at"
            why = P("w", f"{x.name(q)} has gotten most of the time {at_} {spot}" + (f" ({sl})." if sl else "."),
                    f"The {club} have gone with {x.name(q)} {at_} {spot}" + (f", who's at {sl}." if sl else "."),
                    f"{x.name(q)} is the one playing {at_} {spot}" + (f", at {sl}." if sl else "."),
                    f"The job {at_} {spot} has gone to {x.name(q)}" + (f" ({sl})." if sl else "."),
                    f"{x.name(q)} has been the choice {at_} {spot}" + (f" ({sl})." if sl else "."),
                    f"Ahead of him {at_} {spot}: {x.name(q)}" + (f", at {sl}." if sl else "."))
    else:
        st = x.stats["pit"].get(k) or collections.Counter()
        head = P("h", f"{L} wants more work", f"{L} unhappy with his role in the {club} bullpen",
                 f"{L} wants the ball more", f"{L} speaks up about his role", f"Frustrated {L} wants to pitch more", f"{L} looking for more innings")
        lede = P("l", f"{nm} wants to pitch more.", f"{nm} isn't happy with how little he's pitched for the {full}.",
                 f"{nm} has made it known he wants a bigger role in the {club} bullpen.",
                 f"{nm} is tired of waiting in the bullpen.", f"{nm} wants more innings, and he isn't shy about it.",
                 f"The {full} have a reliever who wants the ball: {nm}.")
        apps = st.get("g", 0)
        ipw = lambda o_: N._num(o_ // 3) if not o_ % 3 else ip(o_)  # ("six innings", "5 1/3 innings")
        facts = P("f", f"He's pitched {ipw(st.get('outs', 0))} innings in {x.poss(t)} {G} games.",
                  f"He's been in {apps} of {x.poss(t)} {G} games, for {ipw(st.get('outs', 0))} innings.",
                  f"In {G} games, the {club} have used him {apps} time{'s' if apps != 1 else ''}.",
                  f"He's thrown just {ipw(st.get('outs', 0))} innings in {G} games.",
                  f"He's made just {N._num(apps)} appearance{'s' if apps != 1 else ''} in {G} games.",
                  f"The {club} have called on him {apps} time{'s' if apps != 1 else ''} in {G} games.") if st.get("outs") else \
            P("f0", f"He hasn't gotten an out in {x.poss(t)} {G} games.", f"{G} games in, he's still waiting for a real chance.")
        quote = P("q", *unsaid(MOOD_QUOTES_PEN)).replace("{L}", L)
        pen = sorted((q for q in x.save["rosters"][x.db.franchises.index(t)] if q != k and x.role(q)[0] == "RP"
                      and (x.stats["pit"].get(q) or {}).get("outs", 0) > st.get("outs", 0)),
                     key=lambda q: -(x.stats["pit"].get(q) or {}).get("outs", 0))
        why = ""
        if len(pen) >= 2:
            a1, a2 = pen[0], pen[1]
            why = P("w", f"{x.name(a1)} and {x.name(a2)} have gotten most of the work in relief.",
                    f"The {club} have leaned on {x.name(a1)} and {x.name(a2)} instead.",
                    f"The innings have gone to {x.name(a1)} and {x.name(a2)}.",
                    f"{x.name(a1)} and {x.name(a2)} are the ones getting the ball.",
                    f"Ahead of him in the bullpen: {x.name(a1)} and {x.name(a2)}.",
                    f"The work has gone to {x.name(a1)} and {x.name(a2)}.")
    for words_ in ("I want the ball", "I want to pitch", "I just want to play", "I want to play"):
        if words_ in quote and pick(seed + "hq", 0, 1):  # (a headline from his own words, now and then)
            head = f"{L}: '{words_}'"
            break
    line = x.line(k, suffix=False)
    did = f"He {verb_line(x, k, line, present=True)}.".replace("He is ", "He's ") if line else ""
    pn = x.plus_now(k)
    if did and pn and pn.split()[0].isdigit() and not line[-4:].isdigit():  # (this season's line: its OPS+/ERA+)
        did = did[:-1] + f", {an(int(pn.split()[0]))} {pn}."
        pl_ = int(pn.split()[0])
        if pl_ < 80:  # (the numbers, his side of it or not)
            did += " " + P("x", "He hasn't done much with the chances he's gotten, though.",
                           "The numbers haven't made his case.", "He hasn't forced the issue with his play.", "His numbers don't help his argument.",
                           "He hasn't hit enough to demand more." if kind == "bat" else "He hasn't pitched well enough to demand more.",
                           "His production hasn't backed him up.")
        elif pl_ >= 120:
            did += " " + P("x", "He's made the most of his chances.", "He's done plenty with the time he's gotten.",
                           "The numbers are on his side.", "He's produced when he's played." if kind == "bat" else "He's been good when they've used him.",
                           "He has a case.",
                           "He's done his part when he's been out there.")
    deadline = (datetime.date(N.day(x.today).year, *N.DEADLINE) - N.DAY0).days + 1
    mine = t == c.get("user")
    nxt = P("o", f"The {club} haven't said whether his role will change.",
            f"Whether that changes is up to the {club}.", "For now, nothing has changed.",
            f"It's a situation to watch in {x.city(t)}." if not x.city(t).startswith("the ") else
            f"It's a situation to watch for the {club}.",
            f"The {club} will have to decide what to do.", "Stay tuned.")
    if mine:
        nxt = P("o", "How he's used from here is the manager's call.", "The next move is the manager's.",
                "It's up to the manager now: more at-bats, a trade, or more of the same." if kind == "bat" else
                "It's up to the manager now: more innings, a trade, or more of the same.",
                "The manager has a decision to make.", "It's the manager's move.",
                "The ball's in the manager's court.")
    if 0 < deadline - x.today <= 45 and x.save.get("trade_deadline", True):
        nxt = P("n", "With the trade deadline coming, he's a name to watch.",
                f"If nothing changes, he could be on the move before the deadline.",
                f"The deadline is {N._num((deadline - x.today) // 7)} week{'s' if (deadline - x.today) // 7 != 1 else ''} "
                "away; a player who wants out of a part-time role is one clubs notice." if deadline - x.today >= 7 else
                f"The deadline is days away; a player who wants to {'play' if kind == 'bat' else 'pitch'} is one clubs "
                "notice.",
                f"Clubs looking for {'a bat' if kind == 'bat' else 'bullpen help'} before the deadline will have noticed.",
                f"Rival clubs will be watching as the deadline nears.", f"His name could come up in deadline talks.")
    ctl = x.control_text(k)
    sk = skills_note(x, k, seed + "sk")
    if sk:
        did = (did + " " if did else "") + sk.split(". ")[0].rstrip(".") + "."
    code_ = (x.save.get("status") or {}).get(k)
    if code_ is not None:  # (what his status says he came in expecting: the game's measure)
        r_ = (N.STATUS_PIT if kind == "pen" else N.STATUS_HIT)[code_ % (5 if kind == "pen" else 4)]
        facts += " " + P("e", f"He expected to {EXPECTS[r_]}.", f"He came in expecting to {EXPECTS[r_]}.",
                         f"He was counting on a chance to {EXPECTS[r_]}.")
    blocks = [("p", lede + " " + facts), ("p", quote)]
    if did or why:
        blocks.append(("p", " ".join(z for z in (did, why) if z)))
    blocks.append(("p", " ".join(z for z in (nxt, ctl) if z)))
    dek = (P("d", "He wants to play more.", "The playing time isn't what he expected.", "A frustrated player speaks up.",
                                  "He's not happy on the bench.", "He wants a bigger role.", "He's asking for more at-bats.")
           if kind == "bat" else P("d", "He wants to pitch more.", "The innings aren't what he expected.",
                                   "A frustrated reliever speaks up.", "He's not happy with his role.", "He wants a bigger role.",
                                   "He's asking for more innings."))
    body = lede
    moods[str(k)] = dict(season=x.year, day=x.today, team=t, kind=kind,
                         art=[("Clubhouse"), head, dek, [list(b) for b in blocks], body])
    led["dirty"] = True
    out.append((("Clubhouse", head, dek, x.today, [t], [k], blocks), head, body, N.WEIGHTS["trade"] * 0.8))
    return out


def _pen_words(md, text):
    """a mood callback for a reliever: pitching, not playing"""
    if md.get("kind") != "pen":
        return text
    for a_, b_ in (("wanted to play more", "wanted to pitch more"), ("wanting to play more", "wanting to pitch more"),
                   ("his playing time", "his role in the bullpen"), ("more of it for him", "more innings for him")):
        text = text.replace(a_, b_)
    return text


POS_PLACE_WORD = {"C": "catcher", "1B": "first base", "2B": "second base", "3B": "third base", "SS": "shortstop",
                  "LF": "left field", "CF": "center field", "RF": "right field", "DH": "designated hitter"}


def extension_articles(x, c):
    """A story for each big new deal a club gave one of its own players, from the ledger's contracts
    (N.record_contracts): an extension during the season (in the week after it's seen), or a re-signing or extension
    over the winter (told in the spring and the season's first weeks). The terms, the deal it replaced and how close
    he was to free agency, the raise or cut, his season (last season's, for the winter's), and what the free agent
    projection said he'd have gotten on the open market. [(article, head, body, score)]"""
    led = x.save.get("ledger") or {}
    start, early = season_start(x)
    if x.post:
        return []
    wt = winter(x, start) if start and early else None
    out = []
    for ks, deals in (led.get("contracts") or {}).items():
        d = deals[-1]
        if d["kind"] not in ("extended", "re-signed") or not d.get("old"):
            continue
        live = d.get("live", True)
        if live:  # (during the season: the week after it's seen)
            if x.final or not x.today or not 0 <= x.today - d["day"] <= 7 or d["season"] != x.year:
                continue
            pub = d["day"]
        else:  # (over the winter: told while the season's young)
            if wt is None or d["season"] != wt["year"]:
                continue
            pub = start
        k = int(ks)
        t = x.org(d["team"])
        if x.club_of(k) != t and not (wt and wt["now"].get(k) == t):
            continue
        if not live and wt and wt["was"].get(k) not in (None, t):
            continue  # (he played for another club last season: a new club's deal, not his club keeping him)
        old_pay, left, _ = d["old"]
        if d["season"] + d["years"] - 1 <= d["season"] + max(left, 1) - 1 and not (not live and left <= 0):
            continue  # (no longer than the deal it replaced: a restructured deal, not news)
        val = x.value(k) if live else prev_value(x, wt, k)
        if val < 0.35 and t != c.get("user"):
            continue  # (a depth player's new deal isn't news, but for your club's)
        st_ = _deal_story(x, c, k, t, d, live, val, wt, pub, led)
        if st_:
            out.append((st_, val, k, t, d, live, pub))
    # (the winter's: a story each for your club's and the biggest; the rest in one roundup, not a flood)
    winter_ = [o for o in out if not o[5] and o[3] != c.get("user")]
    keep = set(id(o) for o in sorted(winter_, key=lambda o: -(o[1] + o[4]["pay"] / 8e6))[:20] if o[1] >= 0.55)
    rest = [o for o in winter_ if id(o) not in keep]
    stories = [o[0] for o in out if o[5] or o[3] == c.get("user") or id(o) in keep]
    if len(rest) >= 3:
        rest.sort(key=lambda o: (x.club(o[3]), -o[4]["pay"]))
        items = []
        for _, _, k, t, d, _, _ in rest:
            yrs = "one year" if d["years"] == 1 else f"{N._num(d['years'])} years"
            how = "re-signed" if d["kind"] == "re-signed" else "extended"
            items.append(f"{x.club(t)}: {x.name(k)}, {x.describe(k)}, {how}, {yrs} at {N.money(d['pay'])}"
                         + ("" if d["years"] == 1 else " a season"))
        pub = rest[0][6]
        sd = f"{pub}roundup"
        head = pick(sd, "Who stayed put this winter", "The rest of the winter's re-signings",
                    "Around the league: the players who stayed home", "Staying put: the winter's other new deals", "Home again: the winter's other re-signings",
                    "The players who stayed: a winter roundup")
        n = N._num(len(rest))
        dek = pick(sd + "d", f"{n.capitalize()} more players signed new deals with their own clubs.",
                   f"{n.capitalize()} more re-signings and extensions, club by club.", f"{n.capitalize()} more who stayed with their clubs.",
                   f"The other {n} re-signings and extensions.", f"Every other new deal at home, {n} in all.",
                   f"{n.capitalize()} players who chose to stay.")
        intro = pick(sd + "i", f"Beyond the big names, {n} more players re-signed or extended with their clubs over "
                               "the winter. Here they are, club by club.",
                     f"Not every new deal makes headlines. These {n} players stayed with their clubs this winter.",
                     f"The rest of the winter's business at home: {n} players who re-signed or got extensions.",
                     f"Here are the {n} other players who signed new deals with their clubs this winter.",
                     f"{n.capitalize()} more players stayed home this winter. The list, by club:",
                     f"The headline deals got their own stories. These {n} are the rest.")
        blocks = [("p", intro), ("ul", items)]
        clubs = sorted({o[3] for o in rest}, key=lambda t: x.club(t))
        stories.append((("Re-signed", head, dek, pub, clubs, [o[2] for o in rest][:40], blocks), head, intro,
                        N.WEIGHTS["trade"] * 0.6))
    else:
        stories += [o[0] for o in rest]
    return stories


def _deal_story(x, c, k, t, d, live, val, wt, pub, led):
    old_pay, left, _ = d["old"]
    svc, years, pay = d.get("svc", x.service(k)), d["years"], d["pay"]
    end = d["season"] + years - 1
    ext = d["kind"] == "extended"
    year = d["season"]
    old_end = year + max(left, 1) - 1  # (the old deal's last season)
    # (the seasons the old deal or his service still held him after this one; for the winter's, after last season:
    # -1, a free agent)
    old_after = (max(left - 1, N.FREE_AGENT_SEASONS - svc, 0) if live else
                 max(left - 1, N.FREE_AGENT_SEASONS - svc - 1, -1))
    old_fa = year + old_after
    near = old_after <= (0 if live else -1) + 1  # (a free agent after this season or the next, or one now)
    fa_now = not live and old_after < 0
    if not near and end <= old_fa and t != c.get("user"):
        return None  # (no free-agent years bought: a young player's pay settled, news only for your club)
    age = x.age(k)
    seed = f"{k}{d['day']}deal"
    P = lambda tag, *o: pick(seed + tag, *o)
    nm, last, club, full, desc = x.name(k), x.last(k), x.club(t), x.full(t), x.describe(k)
    n_ = N._num(years)
    a_ = an(years)
    money, old = N.money(pay), N.money(old_pay)
    total = N.money(pay * years)
    yrs = f"{n_}-year"
    one = years == 1
    deal_w = "one-year deal" if one else f"{yrs} deal"
    # the headline
    if live:
        head = P("h", f"{club} extend {last}", f"{last} signs extension with the {club}",
                 f"{club} lock up {last} through {end}", f"{last} staying put: {years}-year deal with the {club}",
                 f"{club} commit to {last} through {end}", f"{last}, {club} agree on extension",
                 f"{last} gets {years}-year extension from the {club}",
                 f"{club} keep {last} off the market" if near else f"{club} sign {last} long-term")
    elif fa_now:
        head = P("h", f"{last} re-signs with the {club}", f"{club} bring back {last}", f"{last} returns to the {club}",
                 f"{last} back with the {club} on {years}-year deal" if not one else f"{last} back with the {club} for one more year",
                 f"{last} passes on free agency, stays with the {club}", f"{club} re-sign {last}",
                 f"{last} stays in {x.city(t)}" if not x.city(t).startswith("the ") else f"{last} stays with the {club}")
    else:
        head = P("h", f"{last}, {club} settle on {years}-year deal", f"{last} signs {years}-year deal with the {club}",
                     f"{club} and {last} agree on {years}-year deal", f"{last} stays with the {club} on {years}-year deal",
                     f"{club} sign {last} for {years} years", f"{last}'s pay settled: {years} years with the {club}") \
            if end <= old_fa else \
            P("h", f"{club} extended {last} over the winter", f"{club} lock up {last} through {end}",
                 f"{last} signs long-term deal with the {club}" if years >= 4 else f"{last} signs {years}-year deal with the {club}",
                 f"{last}, {club} agree on {years}-year extension", f"{club} commit to {last} through {end}",
                 f"{last} extended through {end}", f"{club} tie up {last} through {end}")
    # the lede
    when = "this week"
    if live:
        lede = P("l", f"The {full} signed {desc} {nm} to {a_} {yrs} extension worth {total}, {money} a season, "
                      f"keeping him through {end}.",
                 f"{nm} isn't going anywhere: the {full} gave the {desc} {a_} {yrs} deal at {money} a season, through "
                 f"{end}.",
                 f"The {full} and {nm} agreed on {a_} {yrs} extension: {total} in all, through {end}.",
                 f"The {full} have locked up {nm}, signing the {desc} through {end} for {money} a season.",
                 f"{nm} will be with the {full} through {end}. The {desc} signed {a_} {yrs}, {total} extension {when}.",
                 f"The {full} made a long-term commitment to {nm} {when}: {n_} years and {total}." if years >= 4 else
                 f"The {full} added {N._num(end - old_end)} year{'s' if end - old_end != 1 else ''} to {nm}'s deal "
                 f"{when}, at {money} a season through {end}.",
                 f"{nm} has a new deal: {n_} years and {total} from the {full}, through {end}.",
                 f"The {full} rewarded {nm} {when} with {a_} {yrs} extension at {money} a season.",
                 f"{nm} and the {full} have a deal through {end}: {n_} years, {money} a season.")
    elif fa_now:
        lede = P("l", f"The {full} re-signed {desc} {nm} over the winter, " +
                 (f"a one-year deal worth {money}." if one else f"{a_} {yrs} deal worth {total}."),
                 f"{nm} could have tested free agency this winter. Instead he's back with the {full} on " +
                 (f"a one-year deal at {money}." if one else f"{a_} {yrs}, {total} deal."),
                 f"The {full} kept {nm} in the fold over the offseason, bringing back the {desc} for " +
                 (f"one year at {money}." if one else f"{n_} years at {money} a season."),
                 f"{nm} stayed put this winter, re-signing with the {full}: " +
                 (f"one year, {money}." if one else f"{n_} years, {total}."),
                 f"Rather than let him walk, the {full} brought back {nm} over the winter: " +
                 (f"one year at {money}." if one else f"{n_} years, {money} a season."),
                 f"The {full} didn't let {nm} get away. They re-signed the {desc} this winter, " +
                 (f"one year at {money}." if one else f"{n_} years for {total}."),
                 f"{nm} is back. The {desc} re-signed with the {full} over the offseason, " +
                 (f"a one-year deal at {money}." if one else f"{a_} {yrs} deal at {money} a season."))
    elif end <= old_fa:  # (no free-agent years: his pay settled, not a lock-up)
        lede = P("l", f"The {full} and {nm} settled on {a_} {yrs} deal over the winter, {money} a season.",
                 f"Over the winter, the {full} signed {nm} to {a_} {yrs} deal at {money} a season.",
                 f"{nm} and the {full} agreed on {n_} years at {money} a season this offseason.",
                 f"The {full} settled {nm}'s pay this winter: {n_} years at {money} a season.",
                 f"No arbitration for {nm}: the {full} signed him for {n_} years at {money} a season.",
                 f"{nm} has a new deal with the {full}: {n_} years, {money} a season.",
                 f"This winter the {full} and {nm} agreed to {a_} {yrs} contract at {money} a season.")
    else:
        lede = P("l", f"The {full} signed {desc} {nm} to {a_} {yrs} extension over the winter, {total} through {end}.",
                 f"{nm} got a new deal over the winter: {n_} years and {total} from the {full}.",
                 f"Over the offseason, the {full} locked up {nm} through {end}: {n_} years, {money} a season.",
                 f"{nm} won't reach free agency anytime soon. The {full} extended the {desc} this winter, {n_} years "
                 f"at {money} a season.",
                 f"The {full} spent part of the winter securing {nm}'s future: {a_} {yrs} extension worth {total}."
                 if years >= 3 else f"The {full} and {nm} settled on {a_} {yrs} deal over the winter, {money} a season.",
                 f"The {full} made sure {nm} isn't going anywhere: {a_} {yrs} extension, {total} through {end}.")
    blocks = [("p", lede)]
    # the deal it replaces, and how close he was to leaving
    if live and old_after == 0:
        was = P("o", f"He was in the last year of a deal paying {old} and would have been a free agent after the season.",
                f"His old deal ({old}) was up after this season, and free agency was next.",
                f"He was headed for free agency after the season, on a deal paying {old}.",
                f"Free agency was only months away; he was making {old} in the final year of his contract.",
                f"He was making {old} in the last year of his deal, and the open market was waiting.",
                f"He was due to hit free agency after the season, with {old} left on his old deal.")
    elif live and old_after == 1:
        was = P("o", f"He was a season from free agency, earning {old}.",
                f"He had one more season on his deal ({old}) before he could leave as a free agent.",
                f"With a year left on his deal ({old}), he was a season from the open market.",
                f"He was earning {old}, a year from free agency.",
                f"One more season and he could have walked; he was making {old}.",
                f"Free agency was a year away; his old deal paid {old}.")
    elif fa_now:
        was = P("o", f"His old deal ({old} a season) was up, and he could have left as a free agent.",
                f"He could have tested free agency; his last deal paid {old}.",
                f"His contract ran out after last season, when he was making {old}.",
                f"He was a free agent after earning {old} last season.",
                f"After a deal that paid him {old}, he had the chance to shop himself around.",
                f"He'd earned {old} on his last deal and was free to sign anywhere.")
    elif end > old_fa and svc >= N.FREE_AGENT_SEASONS:
        # (a veteran who's been a free agent before: the deal adds seasons, it doesn't buy out free agency)
        more = end - old_fa
        m_ = "one more season" if more == 1 else f"{N._num(more)} more seasons"
        was = P("o", f"He was signed through {old_fa} at {old}; this keeps him {m_}.",
                f"His old deal paid {old} and ran through {old_fa}. The new one adds {m_}.",
                f"The {club} already had him through {old_fa}, at {old}; now they have him for {m_}.",
                f"He had a year left at {old}, through {old_fa}; the extension tacks on {m_}." if old_after == 0 else
                f"He was under contract through {old_fa} at {old}; the extension tacks on {m_}.",
                f"The club had him through {old_fa} at {old}; now it has him {m_}.",
                f"Instead of letting his deal ({old}, through {old_fa}) run out, the {club} added {m_}.")
    elif end > old_fa:
        bought = end - old_fa
        b_ = f"{N._num(bought)} of his free-agent seasons"
        ctl = "controlled" if not live else "already controlled"
        was = P("o", f"He was earning {old}, and the club {ctl} him through {old_fa}; the deal buys out {b_}.",
                f"The {club} already had him through {old_fa} at {old}; this adds " +
                ("a season he could have spent on the open market." if bought == 1 else
                 f"{N._num(bought)} seasons he could have spent on the open market."),
                f"He wasn't close to free agency: the club controlled him through {old_fa}. The new deal runs "
                f"{N._num(bought)} season{'s' if bought != 1 else ''} past that.",
                f"It covers {b_}; the club already controlled him through {old_fa}, when he was making {old}.",
                f"The club had him through {old_fa} at {old}; now it also has {b_}.",
                f"The {club} weren't in a hurry, with control through {old_fa} at {old}, but now they have {b_} too.")
    elif svc < N.FREE_AGENT_SEASONS and left <= 1:  # (club control, but year to year: the deal settles his pay)
        was = P("o", f"The club already controlled him through {old_fa}; the deal sets his pay instead of going year to "
                     f"year. He was making {old}.",
                f"He was under club control through {old_fa} anyway, at {old}; this settles what he'll make for "
                f"the next {'season' if one else n_ + ' seasons'}.",
                f"The {club} controlled him through {old_fa} regardless; the deal, replacing one that paid {old}, "
                "skips the year-to-year haggling.",
                f"He was already theirs through {old_fa}; the new deal (he was making {old}) just sets the price.",
                f"The {club} had him through {old_fa} either way. He was earning {old}; now his pay is set.",
                f"Nothing changes about how long they have him (through {old_fa}); the pay is settled, up from {old}.")
    else:
        was = P("o", f"He was already signed through {old_fa}, at {old} a season.",
                f"His old deal already ran through {old_fa}, paying {old}.",
                f"The club already had him through {old_fa}; he was making {old}.",
                f"He was signed through {old_fa} already, earning {old}.", f"His previous deal, at {old}, ran through {old_fa}.",
                f"They had him through {old_fa} anyway, at {old} a season.")
    market_ok = False  # (a pay cut to about what the market would pay him: no sacrifice)
    if near and old_pay and pay < old_pay:
        p0 = ((led.get("fa_picks") or {}).get(str(year - 1 if not live else year)) or {}).get(str(k))
        pp0 = p0["proj"][1] if p0 and p0.get("proj") else projected_contract(val, age or 30, old_pay)[1]
        market_ok = bool(pp0) and pay >= 0.85 * pp0
    if old_pay and pay != old_pay:
        ch = abs(pay - old_pay)
        if pay > old_pay:
            was += " " + (P("r", f"His pay more than doubles.", f"It more than doubles his pay.",
                            f"That's {N.money(ch)} a season more than he was making.",
                            f"His salary more than doubles, up {N.money(ch)} a season.", f"It's a big raise: {N.money(ch)} more a season.",
                            f"He's getting more than twice what he made before.")
                          if pay >= 2 * old_pay else
                          P("r", f"It's a raise of {N.money(ch)} a season.", f"He gets {N.money(ch)} more a season.",
                            f"That's {N.money(ch)} a season more than he was making.",
                            f"He'll make {N.money(ch)} a season more than before.", f"His pay goes up {N.money(ch)} a season.",
                            f"That's a {N.money(ch)} bump."))
        elif market_ok:
            # (down from his old deal, but to about what the market would pay: no sacrifice to stay)
            was += " " + P("r", f"The new deal pays {N.money(ch)} a season less, about where the market has him now.",
                           f"His pay comes down {N.money(ch)} a season, to roughly what he'd have gotten elsewhere.",
                           f"That's {N.money(ch)} a season less than his old deal, in line with what he's worth now.",
                           f"The salary drops {N.money(ch)} a season, a market adjustment more than a sacrifice.",
                           f"He makes {N.money(ch)} a season less, about the going rate for him now.",
                           f"It's {N.money(ch)} a season below his old deal, but close to his market value.")
        else:
            was += " " + P("r", f"He took a pay cut of {N.money(ch)} a season to stay.",
                           f"It's {N.money(ch)} a season less than he was making.",
                           f"He's taking less to stay: {N.money(ch)} a season below his old deal.",
                           f"The {club} got him for {N.money(ch)} a season less than " +
                           ("he made last season." if not live else "his old deal."),
                           f"He'll make {N.money(ch)} a season less to stay with the {club}.",
                           f"Staying cost him: {N.money(ch)} a season less than before.")
    elif old_pay:
        was += " " + P("r", f"The pay stays at {money} a season.", f"He'll keep making {money} a season.",
                       f"No raise: still {money} a season.", f"His salary doesn't change: {money} a season.",
                       f"Same pay as before, {money} a season.", f"It's {money} a season, just as before.")
    big_ = len(x.db.franchises)
    seasons_ = {r["year"]: x.db.team_at(r["team"]) for r in x.save["history"].get(k, []) if r["team"] < big_}
    if len(seasons_) >= 5 and all(x.org(v) == x.org(t) for v in seasons_.values()) and d.get("kind") in (
            "re-signed", "extended"):
        was += " " + P("l", f"He's spent his whole career with the {club}.", f"He's never played for anyone else.",
                       f"The {club} are the only big-league club he's known.",
                       f"He's been with the {club} from the start.", f"He's {an(club)} {club} lifer.",
                       f"All {N._num(len(seasons_))} of his big-league seasons have been with the {club}.")
    blocks.append(("p", was))
    # his season
    if live and x.line(k, suffix=False) and x.line(k, suffix=False)[-4:].isdigit():  # (no line this season yet)
        lp = x.line(k, suffix=False)
        blocks.append(("p", P("s", f"Last season he {verb_line(x, k, lp)[:-8]}.", f"He {verb_line(x, k, lp)}.",
                              f"His last season: he {verb_line(x, k, lp)[:-8]}.", f"A year ago he {verb_line(x, k, lp)[:-8]}.",
                              f"He's coming off a season in which he {verb_line(x, k, lp)[:-8]}.",
                              f"In {year - 1}, he {verb_line(x, k, lp)[:-8]}.")
                       + (f" He's {age}." if age else "")))
    elif live:
        line = x.line(k, suffix=False)
        if line:
            note = x.career_note(k, seed)
            bit = P("s", f"He {verb_line(x, k, line, present=True)}" + (f", at {age}" if age else "") + ".",
                    f"This season he {verb_line(x, k, line, present=True)}.",
                    (f"The {age}-year-old {verb_line(x, k, line, present=True)}." if age else
                     f"He {verb_line(x, k, line, present=True)}."),
                    f"So far this season he {verb_line(x, k, line, present=True)}.",
                    f"His season: he {verb_line(x, k, line, present=True)}.",
                    f"He {verb_line(x, k, line, present=True)} this year.")
            blocks.append(("p", (bit + " " + note).strip().replace("He is ", "He's ").replace("he is ", "he's ")))
    else:
        line = prev_line(x, wt, k)
        if line:
            past = verb_line(x, k, line + f" in {year - 1}")  # ("hit .285 with 12 HR and 40 RBI in 2007")
            blocks.append(("p", P("s", f"Last season he {past[:-8]}.", f"He {past}.",
                                  f"He's coming off a season in which he {past[:-8]}.",
                                  f"In {year - 1}, he {past[:-8]}.", f"A year ago he {past[:-8]}.", f"His last season: he {past[:-8]}.") + (f" He's {age}." if age else "")))
    sk = skills_note(x, k, seed + "sk")
    if sk and blocks and blocks[-1][0] == "p":  # (what kind of player they're paying for)
        blocks[-1] = ("p", blocks[-1][1] + " " + sk)
    # paying for the past: a deal for a player having a poor season
    kind_ = (x.career(k) or {}).get("kind") if live else None
    if kind_ in ("down", "worst") and pay >= old_pay:
        blocks.append(("p", P("t", f"The {club} are paying for his track record, not this season.",
                              "It's a bet that this season is the exception.",
                              f"The {club} are looking past the numbers this year.",
                              "It's a show of faith in a player having a rough year.", f"The {club} believe this season is a blip.",
                              "It's a vote of confidence despite the numbers.")))
    # where it puts him on the payroll
    mates = [m for m in x.cn["roster_of"].get(t, []) if m != k]
    above = sorted((x.pay(m)[0], m) for m in mates if x.pay(m)[0] > pay)
    if mates and not above and pay >= 3_000_000:
        blocks.append(("p", P("$", f"He's now {x.poss(t)} highest-paid player.",
                              f"Nobody on the {club} makes more.", f"It makes him the top earner on the {club}.", f"No one on the {club} earns more now.",
                              f"He tops the {club} payroll.", f"He's the {club}' highest-paid player now.")))
    elif len(above) == 1 and pay >= 3_000_000:
        blocks.append(("p", P("$", f"Only {x.name(above[0][1])} makes more on the {club}.",
                              f"Among the {club}, only {x.name(above[0][1])} is paid more.", f"He's second on the {club} payroll, behind {x.name(above[0][1])}.",
                              f"Only {x.name(above[0][1])} out-earns him on the {club}.", f"That's the second-biggest salary on the {club}, after {x.name(above[0][1])}.",
                              f"{x.name(above[0][1])} is the only {club} player who makes more.")))
    if age and age >= 34 and years >= 3:
        blocks.append(("p", P("a", f"That's a long commitment for a {age}-year-old.",
                              f"It's a lot of years for a player who's {age}.",
                              f"The {club} are betting he ages well: he's {age}, and the deal runs through {end}.",
                              f"He'll be {age + years - 1} when it ends.", f"It runs to age {age + years - 1}; that's a risk.",
                              f"The back end of this deal could get expensive: he's {age}.")))
    elif age and age <= 26 and years >= 5:
        blocks.append(("p", P("a", f"It's a bet on {an(age)} {age}-year-old's best years still being ahead of him.",
                              f"At {age}, his best seasons may still be to come, and the {club} have them.",
                              f"The {club} get his age-{age + 1} through age-{age + years} seasons.",
                              f"At {age}, he's just entering his prime.", f"The {club} are buying his prime years.",
                              f"He's {age}; the best may be ahead.")))
    # against the market: what the free agent projection said he'd get
    if near:
        board = (led.get("fa_picks") or {})
        p_ = (board.get(str(year - 1)) or {}).get(str(k)) if not live else (board.get(str(year)) or {}).get(str(k))
        if p_ and p_.get("proj"):
            py, pp = p_["proj"]
        else:
            py, pp = projected_contract(val, age or 30, old_pay)
        ratio = pay / pp if pp else 1
        v_ = "discount" if ratio < 0.85 else "premium" if ratio > 1.15 else "market"
        pys = f"{N._num(py)} year{'s' if py != 1 else ''}"
        verdict = {"discount": P("v", "This deal comes in under that.", f"The {club} did well to get him for less.",
                                 "That makes it something of a hometown discount.",
                                 "He left some money on the table to stay.", "It's a team-friendly deal.", f"The {club} got a bargain."),
                   "premium": P("v", "The club paid more than that to keep him.",
                                f"The {club} paid extra to keep him off the market.",
                                "They paid up to avoid a bidding war.", "It's a premium, the price of not letting him go.", f"The {club} paid above market.",
                                "Keeping him cost extra."),
                   "market": P("v", "This deal is right around that.", "It's about what he'd have gotten elsewhere.",
                               "The price is about what the market would have paid.", "That's a fair deal for both sides.", "Neither side gave much ground.", "It's a market-rate deal.")}[v_]
        had = "Had he reached" if not fa_now else "Had he signed elsewhere on"
        say = P("m", f"On the open market, our free agent projection had him at {pys} and {N.money(pp)} a season. {verdict}",
                f"Our projection for him as a free agent: {pys} at {N.money(pp)} a season. {verdict}",
                f"{had} the open market, we figured he'd get {pys} at {N.money(pp)} a season. {verdict}",
                f"We projected {pys} at {N.money(pp)} a season for him in free agency. {verdict}",
                f"We had him getting {pys} at {N.money(pp)} a season as a free agent. {verdict}",
                f"Our board's number: {pys}, {N.money(pp)} a season. {verdict}")
        if years >= py + 2:
            say += " " + P("y", "The years are the bigger win for him.", f"He also got more years than we expected.",
                           f"The {N._num(years)} years are more than the market likely would have given him.",
                           "The length is where he won.", "He got security, too: more years than we figured.",
                           "Don't overlook the years.")
        if p_:
            stayed = p_["pick"] == p_["was"]
            if live:
                say += " " + (P("b", f"Our free agent board had him No. {p_['rank']} and picked him to stay.",
                                f"He was No. {p_['rank']} on our free agent board, and we had him staying put.",
                                f"We'd ranked him No. {p_['rank']} and expected him to stay.",
                                f"No. {p_['rank']} on our board, and we figured he'd be back. Good call so far.",
                                f"We had him staying put, at No. {p_['rank']} on our free agent board.")
                              if stayed else
                              P("b", f"Our free agent board had him No. {p_['rank']} and picked him to sign with the "
                                     f"{x.club(p_['pick'])}; that won't happen now.",
                                f"We had him No. {p_['rank']} on the board, headed to the {x.club(p_['pick'])}. "
                                "Not anymore.",
                                f"We had No. {p_['rank']} signing with the {x.club(p_['pick'])}; he's staying put instead.",
                                f"Our pick for him (No. {p_['rank']}) was the {x.club(p_['pick'])}. That's off now.",
                                f"We picked the {x.club(p_['pick'])} for our No. {p_['rank']} free agent. Scratch that."))
            else:
                say += " " + (P("b", f"We had him No. {p_['rank']} on our free agent board and figured he'd stay, and he did.",
                                f"Our board (No. {p_['rank']}) picked him to stay, and he did.",
                                f"No. {p_['rank']} on our board, picked to stay. Right on that one.",
                                f"We called this: No. {p_['rank']} on the board, staying home.",
                                f"Our free agent board had him No. {p_['rank']} and staying. Nailed it.")
                              if stayed else
                              P("b", f"We had him headed to the {x.club(p_['pick'])} (No. {p_['rank']} on our board). "
                                     "We were wrong.",
                                f"Our free agent board, which had him No. {p_['rank']}, sent him to the "
                                f"{x.club(p_['pick'])}. He stayed home instead.",
                                f"Our board (No. {p_['rank']}) had him leaving for the {x.club(p_['pick'])}. He didn't.",
                                f"So much for our pick of the {x.club(p_['pick'])} for our No. {p_['rank']} free agent.",
                                f"Our No. {p_['rank']} free agent was supposed to land with the {x.club(p_['pick'])}. Missed that one."))
        blocks.append(("p", say))
    if live and x.contending(t) and x.standing(t):
        rec_, st_ = x.record(t), x.standing(t)
        winning = (lambda r: bool(r) and r[0] > r[1])(x.rec.get(t))
        if winning:
            blocks.append(("p", P("c", f"The {club} ({rec_}) are {st_}.",
                                  f"It's a vote of confidence from a club that's {st_} at {rec_}.",
                                  f"With the {club} {st_}, it's a sign they're serious about this season.",
                                  f"The timing fits: the {club} are {rec_} and {st_}.",
                                  f"For a club {st_} at {rec_}, keeping him was a priority.",
                                  f"The {club} are {rec_}, {st_}, and he's part of why." if val >= 0.8 else
                                  f"The {club} ({rec_}) are {st_} and want him around for the stretch.")))
        else:
            blocks.append(("p", P("c", f"The {club} ({rec_}) are {st_}.",
                                  f"The {club} ({rec_}) are {st_} and want him around for the push.",
                                  f"At {rec_}, the {club} are still {st_}, and they're keeping him for the " +
                                  ("race." if "first" in st_ or "leading" in st_ else "climb."),
                                  f"The {club} haven't played their best ({rec_}), but they're {st_}.",
                                  f"With the {club} {st_} at {rec_}, he's part of the plan now.",
                                  f"At {rec_}, the {club} are {st_}, and he's a big reason.")))
    elif live and age and age <= 29 and x.standing(t):
        blocks.append(("p", P("c", f"The {club} ({x.record(t)}) are out of the race, but they see him as part of "
                                   "what comes next.",
                              f"At {x.record(t)}, the {club} are building for later, and he's part of the plan.",
                              f"The {club} ({x.record(t)}) won't make the postseason, but he's in their future.",
                              f"It's a deal with next year in mind for the {club} ({x.record(t)}).",
                              f"The {club} are looking ahead, and he's in the picture.",
                              f"Out of it at {x.record(t)}, the {club} are locking in pieces for later.")))
    fa_new = max(end, year + N.FREE_AGENT_SEASONS - svc - (0 if live else 1))
    if fa_new == year:  # (a one-year deal: the market again next winter)
        blocks.append(("p", P("f", "He can be a free agent again after the season.",
                              "It's a one-year deal, so he could be back on the market next winter.",
                              "The two sides will be back at it after the season.", "Free agency is only a year away again.",
                              "It's a short commitment for both sides.", "He's signed through this season only.")))
    else:
        blocks.append(("p", P("f", f"He can't become a free agent until after the {fa_new} season.",
                              f"Free agency is off the table until after {fa_new}.",
                              f"The earliest he can leave as a free agent now is after {fa_new}.",
                              f"He's theirs through {fa_new}.", f"The {club} have him through {fa_new}.",
                              f"He won't see the open market until after {fa_new}.")))
    dek = (f"One year, {money}." if one else f"{n_.capitalize()} years, {money} a season.") + \
        ("" if live else P("d", " Done over the winter.", " An offseason deal.", "", " Signed in the offseason.", "", " A winter deal."))
    body = P("bd", f"{nm} is staying with the {club} through {end}.", f"The {club} keep {nm} through {end}.",
             f"{nm} signs on with the {club} through {end}.", f"{nm} will be with the {club} through {end}.",
             f"{nm} has a new deal with the {club}, through {end}.", f"The {club} lock up {nm} through {end}.")
    md = mood_of(x, k, team=t)
    if md and md["day"] < d["day"]:  # (he'd said he was unhappy with his role: the deal says they've moved on)
        blocks.insert(min(2, len(blocks)), ("p", _pen_words(md, P("md", "Earlier, he'd said he wasn't happy with his playing time. "
                                                         "The new deal suggests the two sides are past that.",
                                                   "Not long ago he'd complained about his role. Now he's committed to "
                                                   "staying.",
                                                   "He'd said he wanted to play more; staying says he expects to.",
                                                   "Not long ago he was unhappy with his role. A new contract usually "
                                                   "means a bigger one.",
                                                   "His complaints about playing time earlier didn't stop him from staying.",
                                                   "The playing-time grumbling is in the past, apparently."))))
    kind = "Extension" if ext else "Re-signed"
    return ((kind, head, dek, pub, [t], [k], blocks), head, body,
            N.WEIGHTS["trade"] * (0.6 + val) * (1.3 if t == c.get("user") else 1.0) * (1.0 if live else 0.7))


POS_NOUN = {0: "starter", 10: "reliever", 1: "catcher", 2: "first baseman", 3: "second baseman", 4: "third baseman",
            5: "shortstop", 6: "left fielder", 7: "center fielder", 8: "right fielder", 9: "designated hitter"}


def position_articles(x, c):
    """A story for each player the game now lists at a new position (the ledger's position_moves: a move made in the
    game, as the save shows it), in the week after it's seen, or, made over the winter, in the spring: from short
    to third, the rotation to the bullpen. Who'd been starting there (the box scores), and who's left at his old
    spot. [(article, head, body, score)]"""
    led = x.save.get("ledger") or {}
    start, early = season_start(x)
    if x.post:
        return []
    out = []
    big = len(x.db.franchises)
    on = {q for i, v in x.save["rosters"].items() if i < big for q in v}
    for mv in led.get("position_moves") or []:
        k, old, new, t = mv["player"], mv["old"], mv["new"], x.org(mv["team"])
        if mv.get("live", True):
            if x.final or not x.today or not 0 <= x.today - mv["day"] <= 7:
                continue
            pub = mv["day"]
        else:
            if not (start and early) or (x.today and x.today - start > 14):
                continue
            pub = start
        if k not in on or x.club_of(k) != t or N.listed_code(x.db, k) != new:
            continue  # (not on the big club, or moved again since)
        if x.value(k) < 0.25 and t != c.get("user"):
            continue
        if mv.get("kind") == "second":
            if N.second_code(x.db, k) == mv["second"]:  # (not changed again since)
                a_ = second_story(x, c, mv, k, t, pub)
                if a_:
                    out.append(a_)
            continue
        seed = f"{k}{mv['day']}pos"
        P = lambda tag, *o: pick(seed + tag, *o)
        nm, last, club, full = x.name(k), x.last(k), x.club(t), x.full(t)
        was, now = POS_NOUN.get(old, "player"), POS_NOUN.get(new, "player")
        place = {0: "the rotation", 10: "the bullpen"}.get(new, N.POS_PLACE.get(new, now))
        if new == 10 and old == 0:
            head = P("h", f"{club} move {last} to the bullpen", f"{last} heads to the {club} bullpen",
                     f"{last} out of the rotation, into the bullpen", f"{last} to the {club} pen",
                     f"{club} shift {last} to relief", f"{last} loses rotation spot")
            lede = P("l", f"The {full} have moved {nm} from the rotation to the bullpen.",
                     f"{nm} is a reliever now: the {full} have taken him out of the rotation.",
                     f"The {full} have sent {nm} to the bullpen.", f"{nm}'s time in the rotation is over, for now: the {full} moved him to relief.",
                     f"The {full} will use {nm} in relief from here.", f"{nm} is out of the {full} rotation and into the bullpen.")
        elif new == 0 and old == 10:
            head = P("h", f"{last} moves into the {club} rotation", f"{club} give {last} a rotation spot",
                     f"{last} goes from the bullpen to the rotation", f"{last} gets a chance to start for the {club}",
                     f"{club} move {last} into the rotation", f"{last} starting now for the {club}")
            lede = P("l", f"The {full} have moved {nm} from the bullpen into the rotation.",
                     f"{nm} is a starter now: the {full} have given him a spot in the rotation.",
                     f"Out of the bullpen and into the rotation: the {full} have made {nm} a starter.",
                     f"The {full} are giving {nm} a turn in the rotation.", f"{nm} will start for the {full} from here.",
                     f"{nm} moves from relief into the {full} rotation.")
        elif new in (0, 10):
            head = P("h", f"{club} turn {last} into a pitcher", f"{last} moves to the mound for the {club}", f"{last} gives pitching a try", f"{club} move {last} to the mound",
                     f"{last} switches to pitching", f"From the field to the mound: {last}")
            lede = f"The {full} have moved {nm}, a {was} until now, to the mound as a {now}."
        elif old in (0, 10):
            head = P("h", f"{last} moves off the mound to {place}", f"{club} make {last} a {now}", f"{last} gives up pitching for {place}", f"{last} off the mound, now at {place}",
                     f"{club} move {last} from pitcher to {place}", f"{last} trades the mound for {place}")
            lede = f"The {full} have taken {nm} off the mound: he's listed at {place} now."
        else:
            head = P("h", f"{club} move {last} to {place}", f"{last} shifts to {place}",
                     f"{last} switches to {place} for the {club}", f"{last} is the {club}' {now} now"
                     if club.endswith(("s", "Sox")) else f"{last} is the {club}'s {now} now", f"{last} takes over at {place}",
                     f"New position for {last}: {place}")
            lede = P("l", f"The {full} have moved {nm} from {N.POS_PLACE.get(old, was)} to {place}.",
                     f"{nm} has a new position: the {full} have moved the {was} to {place}.",
                     f"{nm}, a {was} until now, is the {full}' new {now}." if full.endswith(("s", "Sox")) else
                     f"{nm}, a {was} until now, is the {full}'s new {now}.",
                     f"The {full} are moving {nm} to {place}.", f"{nm} will play {place} for the {full} now.",
                     f"After time as a {was}, {nm} is playing {place} for the {full}.")
        blocks = [("p", lede)]
        line = x.line(k, suffix=False)
        if line and not line[-4:].isdigit():
            blocks.append(("p", (f"He {verb_line(x, k, line + ' in ' + str(x.stats.get('year')))}." if x.stats.get("last_season") and
                              x.stats.get("year") else f"He {verb_line(x, k, line, present=True)}.".replace("He is ", "He's "))))
        d_ = defense_note(x, k) if new in N.POS_PLACE and new != 9 else None  # (his glove at the new spot)
        if d_:
            lead_ = pick(f"{seed}dn", "In the field, ", "Defensively, ", "As for the glove: ", "", "With the glove, ", "At his new spot, ", "")
            ln_ = pick(f"{seed}dl", *DEFENSE_LINES[d_])
            blocks.append(("p", lead_ + (ln_[0].lower() + ln_[1:] if lead_ else ln_)))
        # from the box scores: who'd been starting there, his own starts there, and who's left at his old spot
        if new in N.POS_PLACE and new != 9:
            games = sorted((g for g in x.save["games"] if g["played"] and t in (g["home"], g["away"])
                            and (x.today or 0) - 20 <= g["day"] <= (x.today or 0)), key=lambda g: g["day"])[-15:]
            orders = [((x.c.get("box") or {}).get(N.game_key(g)) or {}).get("order", {}).get(t) for g in games]
            orders = [o for o in orders if o]
            if orders:
                there = collections.Counter(q for o in orders for q, p_ in o.items() if p_ == new and q != k)
                mine_ = sum(1 for o in orders if o.get(k) == new)
                bits = []
                if there:
                    q, n = there.most_common(1)[0]
                    bits.append(P("o", f"{x.name(q)} had made {N._num(n)} of the club's last {N._num(len(orders))} "
                                       f"starts at {place}.",
                                  f"Before the move, {x.name(q)} had started {N._num(n)} of the last "
                                  f"{N._num(len(orders))} games at {place}.",
                                  f"{x.name(q)} had been the regular at {place}: {N._num(n)} of the last {N._num(len(orders))} starts.",
                                  f"Until now, {place} belonged to {x.name(q)}, with {N._num(n)} of the last {N._num(len(orders))} starts.",
                                  f"{x.name(q)} had been the man at {place}, starting {N._num(n)} of the last {N._num(len(orders))}."))
                if mine_:
                    bits.append(f"{last} himself had already started {N._num(mine_)} game{'s' if mine_ != 1 else ''} there.")
                if bits:
                    blocks.append(("p", " ".join(bits)))
        sc = N.second_code(x.db, k)
        if sc is not None and old in N.POS_PLACE:
            if old in N.second_spots(x.db, k):
                blocks.append(("p", P("2", f"He can still play {N.POS_PLACE[old]}: it's his secondary position now." if
                                      1 <= sc <= 9 else f"He can still play {N.POS_PLACE[old]}, with "
                                      f"{N.SECOND_WORDS[sc]} as his secondary position.",
                                      f"{N.POS_PLACE[old][0].upper() + N.POS_PLACE[old][1:]} stays on his card as a "
                                      "secondary position, so he's still an option there.",
                                      f"He's not leaving {N.POS_PLACE[old]} behind entirely; it's still on his card.",
                                      f"If needed, he can still play {N.POS_PLACE[old]}.",
                                      f"{N.POS_PLACE[old][0].upper() + N.POS_PLACE[old][1:]} is still on the table for him.")))
            else:
                blocks.append(("p", f"His secondary position is {second_place(sc)}."))
        elif new in N.POS_PLACE and old in N.POS_PLACE and sc is None:
            blocks.append(("p", P("2", f"He has no secondary position listed, so it's {place} or the bench.",
                                  f"It's a clean switch: he isn't listed anywhere else.", f"{place[0].upper() + place[1:]} is his only listed position now.",
                                  "He doesn't have a backup spot listed.", "There's no secondary position on his card.",
                                  f"It's {place} or nothing now; no other spot is listed.")))
        if old in N.POS_PLACE and old not in (6, 7, 8, 9):
            left_ = [q for q in x.cn["roster_of"].get(t, []) if q != k and N.listed_code(x.db, q) == old]
            if left_:
                q = max(left_, key=x.value)
                blocks.append(("p", P("s", f"That leaves {N.POS_PLACE[old]} to {x.name(q)}.",
                                      f"{x.name(q)} is the {club}' {was} now." if club.endswith(("s", "Sox")) else
                                      f"{x.name(q)} is the {club}'s {was} now.",
                                      f"{N.POS_PLACE[old][0].upper() + N.POS_PLACE[old][1:]} now belongs to {x.name(q)}.",
                                      f"{x.name(q)} takes over at {N.POS_PLACE[old]}.", f"His old spot goes to {x.name(q)}.",
                                      f"{x.name(q)} gets the job at {N.POS_PLACE[old]}.")))
            else:
                blocks.append(("p", f"The {club} have no one else listed at {N.POS_PLACE[old]}."))
        dek = f"From {N.POS_PLACE.get(old, {0: 'the rotation', 10: 'the bullpen'}.get(old, was))} to {place}."
        out.append((("Position", head, dek, pub, [t], [k], blocks), head, lede,
                    N.WEIGHTS["trade"] * (0.35 + 0.5 * x.value(k)) * (1.5 if t == c.get("user") else 1.0)))
    return out


def second_place(sc):
    """ "third base", "the outfield", "anywhere on the field (a utility man)" """
    return N.SECOND_WORDS.get(sc) or N.POS_PLACE.get(sc, "another spot")


def at_place(sc):
    """ "at third base", "behind the plate", "in left field", "in the outfield", "all over the field" """
    return {1: "behind the plate", 6: "in left field", 7: "in center field", 8: "in right field", 11: "in the outfield",
            12: "in the infield", 13: "all over the field"}.get(sc) or f"at {N.POS_PLACE.get(sc, 'another spot')}"


def second_story(x, c, mv, k, t, pub):
    """A player listed at a new secondary position (his main one unchanged): what he can play now, and where it
    gives his club another option. (article, head, body, score) or None"""
    sc, was = mv["second"], mv.get("was_second")
    seed = f"{k}{mv['day']}sec"
    P = lambda tag, *o: pick(seed + tag, *o)
    nm, last, club, full = x.name(k), x.last(k), x.club(t), x.full(t)
    code = N.listed_code(x.db, k)
    now = POS_NOUN.get(code, "player")
    spot = second_place(sc)
    poss = f"{full}'" if full.endswith(("s", "Sox")) else f"{full}'s"
    if sc == 13:
        head = P("h", f"{last} becomes a utility man for the {club}", f"{club} list {last} as a utility man",
                 f"{last} can play all over for the {club} now", f"{last} becomes a jack-of-all-trades", f"{club} expand {last}'s role",
                 f"{last} now a utility option for the {club}")
        lede = P("l", f"{nm}, the {poss} {now}, is now listed as a utility man: he can fill in all over the field.",
                 f"The {full} have made {nm} a utility man. He's still their {now}, but he can play just about "
                 "anywhere now.",
                 f"{nm} can play all over the field for the {full} now; he's listed as a utility man.",
                 f"The {full} list {nm}, their {now}, as a utility man.", f"{nm} is a utility man now, as well as the {poss} {now}.",
                 f"Versatility for the {full}: {nm} is now listed as a utility man.")
    elif sc in (11, 12):
        head = P("h", f"{last} adds {spot} to his game", f"{last} can play anywhere in {spot} for the {club} now",
                 f"{club} widen {last}'s role", f"{last} gains versatility", f"{last} adds a position for the {club}",
                 f"{last} gets more flexible for the {club}")
        lede = P("l", f"{nm}, the {poss} {now}, is now listed with {spot} as his secondary position.",
                 f"The {full} can use {nm} anywhere in {spot} now: it's listed as his secondary position.",
                 f"{nm} can move around now: the {full} have him down for anywhere in {spot}, not just "
                 f"{N.POS_PLACE.get(code, now)}.",
                 f"{nm} is now listed anywhere in {spot}, a new secondary position.",
                 f"More flexibility for the {full}: {nm} can play anywhere in {spot}.",
                 f"{nm} is now listed for anywhere in {spot}, giving the {full} more options.")
    else:
        head = P("h", f"{last} adds {spot} for the {club}", f"{last} picks up {spot} as a second position",
                 f"{club} list {last} at {spot}, too", f"{last} learns {spot}", f"{last} gets {spot} as a second position", f"{last} now an option at {spot}")
        lede = P("l", f"{nm}, the {poss} {now}, is now listed at {spot} as his secondary position.",
                 f"The {full} have added {spot} to {nm}'s card as a secondary position.",
                 f"{nm} can play {spot} now: the {full} list it as his secondary position.",
                 f"{nm} has picked up a second position: {spot}.", f"{spot[0].upper() + spot[1:]} is now on {nm}'s card as a secondary spot.",
                 f"The {full} can use {nm} at {spot} too.")
    blocks = [("p", lede)]
    if was not in (None, "unseen"):
        blocks.append(("p", P("w", f"He'd been listed as a backup {at_place(was)}.",
                              f"It replaces {second_place(was)} as his secondary spot.",
                              f"Before, his secondary position was {second_place(was)}.", f"His old secondary spot was {second_place(was)}.",
                              f"That's a change from {second_place(was)}.", f"He used to be listed at {second_place(was)}.")))
    else:
        blocks.append(("p", P("w", "He hadn't had a secondary position before.",
                              f"Until now, {N.POS_PLACE.get(code, 'his own spot')} was the only position he was "
                              "listed at.",
                              "It's his first secondary position.", "He's never had a second spot listed before.",
                              "This is new for him.", "Until now, he had just the one position.")))
    spots = N.second_spots(x.db, k)
    there = []
    for q in spots:
        here = [q_ for q_ in x.cn["roster_of"].get(t, []) if q_ != k and N.listed_code(x.db, q_) == q]
        if here:
            there.append((q, max(here, key=x.value)))
    if len(spots) == 1 and there:
        q, who = there[0]
        blocks.append(("p", P("t", f"{x.name(who)} is the {club}' regular {POS_NOUN[q]}, so it gives them another "
                                   "option there." if club.endswith(("s", "Sox")) else
                              f"{x.name(who)} is the {club}'s regular {POS_NOUN[q]}, so it gives them another option "
                              "there.",
                              f"It gives the {club} cover behind {x.name(who)} at {N.POS_PLACE[q]}.",
                              f"He's a backup there behind {x.name(who)}, for now.", f"{x.name(who)} has the job there; he's the backup.",
                              f"He'll back up {x.name(who)} at {N.POS_PLACE[q]}.", f"Behind {x.name(who)}, he's the next option.")))
    elif len(spots) == 1:
        blocks.append(("p", P("t", f"The {club} have no one else listed at {N.POS_PLACE[spots[0]]}, so he could see "
                                   "time there.",
                              f"No one else on the {club} is listed at {N.POS_PLACE[spots[0]]}: it could be his "
                              "spot before long.",
                              f"{N.POS_PLACE[spots[0]][0].upper() + N.POS_PLACE[spots[0]][1:]} is wide open on the {club}.",
                              f"The {club} need someone at {N.POS_PLACE[spots[0]]}; he could be it.",
                              f"Nobody else on the roster plays {N.POS_PLACE[spots[0]]}.",
                              f"With no one else listed at {N.POS_PLACE[spots[0]]}, he could get the job.")))
    elif spots and len(there) < len(spots):
        open_ = [N.POS_PLACE[q] for q in spots if q not in dict(there)]
        blocks.append(("p", f"The {club} have no one else listed at {listed(open_)}."))
    line = x.line(k, suffix=False)
    if line and not line[-4:].isdigit():
        blocks.append(("p", (f"He {verb_line(x, k, line + ' in ' + str(x.stats.get('year')))}." if x.stats.get("last_season") and
                              x.stats.get("year") else f"He {verb_line(x, k, line, present=True)}.".replace("He is ", "He's "))))
    dek = f"{N.POS_PLACE.get(code, now)[0].upper() + N.POS_PLACE.get(code, now)[1:]}, and now {spot}."
    return (("Position", head, dek, pub, [t], [k], blocks), head, lede,
            N.WEIGHTS["trade"] * (0.25 + 0.4 * x.value(k)) * (1.5 if t == c.get("user") else 1.0))


def fa_picks_articles(x, c):
    """In the spring after a free agent class: where League News said each of its big board would sign, against where
    each did (the club he's on now). [(article, head, body, score)]"""
    led = x.save.get("ledger") or {}
    start, early = season_start(x)
    if not start or not early or x.post:
        return []
    year = N.day(start).year
    picks = (led.get("fa_picks") or {}).get(str(year - 1))
    if not picks:
        return []
    names = led.get("names") or {}
    nm = lambda k: ((led.get("gone") or {}).get(str(k)) or [None])[0] or x.db.name(k) or (x.save.get("names") or {}).get(k) or names.get(str(k)) or "?"
    right, rows = 0, []
    turn = collections.Counter()
    for ks, p in sorted(picks.items(), key=lambda kv: kv[1]["rank"]):
        k = int(ks)
        now = x.club_of(k)
        said = p["pick"]
        S, W_ = x.club(said), x.club(p["was"]) if p["was"] in x.db.franchises else ""
        stay = said == p["was"]
        if now is None:
            rows.append(pick(ks + "no", f"{nm(k)}: we said {'he would stay with the ' + S if stay else 'the ' + S}; "
                             "he isn't on a big-league roster.",
                             f"{nm(k)}: no big-league job yet. We'd had him {'staying with the ' + S if stay else 'going to the ' + S}.",
                             f"{nm(k)}: still without a big-league club; we'd said the {S}.",
                             f"{nm(k)}: out of the majors for now. Our pick was the {S}.",
                             f"{nm(k)}: unsigned by a big-league club. We had the {S}."))
            continue
        ok = now == said
        right += ok
        N_ = x.club(now)
        if ok:
            o = ([f"{nm(k)}: we said he'd stay with the {S}, and he did.", f"{nm(k)}: back with the {S}, as we said.",
                  f"{nm(k)}: called it. He stayed with the {S}."] if stay else
                 [f"{nm(k)}: we said the {S}. Right.", f"{nm(k)}: we had him with the {S}, and that's where he signed.",
                  f"{nm(k)}: called it, the {S}.", f"{nm(k)}: the {S}, as predicted."])
        elif now == p["was"]:
            o = [f"{nm(k)}: we said the {S}; he's with the {N_}, where he was.",
                 f"{nm(k)}: we had him leaving for the {S}, but he stayed with the {N_}.",
                 f"{nm(k)}: he stayed put with the {N_}. We'd said the {S}."]
        elif stay:
            o = [f"{nm(k)}: we thought he'd stay with the {S}; he left for the {N_}.",
                 f"{nm(k)}: we said he'd stay put. Instead he signed with the {N_}.",
                 f"{nm(k)}: not back with the {S}, as we'd said, but with the {N_}."]
        else:
            o = [f"{nm(k)}: we said the {S}; he signed with the {N_}.", f"{nm(k)}: not the {S}, as we said, but the {N_}.",
                 f"{nm(k)}: we missed. He went to the {N_}, not the {S}."]
        cat_ = ("ok" if ok else "") + ("s" if stay else "") + ("w" if now == p["was"] else "")
        i_ = (zlib.crc32(f"{year}{cat_}".encode()) + turn[cat_]) % len(o)  # (each kind of line in turn, not twice in a row)
        turn[cat_] += 1
        rows.append(o[i_])
    n = len(rows)
    if not n:
        return []
    nn = (lambda v: str(v)) if n > 9 else N._num
    blocks = [("p", f"Last winter we predicted where each of the top {n} free agents would sign. We got {nn(right)} "
                    f"of {nn(n)} right." + (" Not bad." if right >= n * 0.6 else " The market had other ideas."
                                                  if right <= n * 0.3 else "")), ("ul", rows)]
    head = pick(f"{year}fap", f"Grading our free agent picks: {right} of {n}", f"Where the free agents went, and "
                "where we said they would", f"Our free agent picks: {right} of {n} right",
                "We predicted the free agent market. Here's how we did", "Free agent picks, graded",
                f"Report card: {right} of {n} free agent picks")
    return [(("Free agents", head, "Last winter's predictions against where the players signed.", start, [], [], blocks),
             head, f"We had {nn(right)} of {nn(n)} free agents right.", N.WEIGHTS["trade"] * 0.7)]


# ---- your club's notebook (a week at a time) ------------------------------------------------------------------------
def notebook_articles(x, c):
    """Your club's week: its record and where it stands, who's hot and who's cold (this season's lines against the
    backup about a week back), its moves and injuries, and the week ahead with the probable starters. Once a week of
    the season (the first edition in a new week: none if the previous edition was in the same one); the regular
    season. [(article, head, body, score)]"""
    t = c.get("user")
    start, early = season_start(x)
    if t is None or not start or x.post or x.final or not x.today or x.today - start < 6:
        return []
    wk = (x.today - start) // 7
    prev = x.save.get("prev")
    if prev:
        pd_ = max((g["day"] for g in prev["games"] if g["played"]), default=None)
        if pd_ and pd_ >= start and (pd_ - start) // 7 == wk:
            return []
    since = x.today - 7
    mine = [g for g in x.save["games"] if g["played"] and since < g["day"] <= x.today and t in (g["home"], g["away"])]
    if not mine:
        return []
    num, C = N._num, x.club(t)
    w = sum(1 for g in mine if (g["hr"] > g["ar"]) == (g["home"] == t))
    l = len(mine) - w
    rs = sum(g["hr"] if g["home"] == t else g["ar"] for g in mine)
    ra = sum(g["ar"] if g["home"] == t else g["hr"] for g in mine)
    seed = f"{t}{wk}nb"
    spot = x.standing(t) if hasattr(x, "standing") else ""
    # (no runs scored or allowed all week: the seed "" always picks the first way, which says it as a score)
    first = pick(seed + "a" if rs and ra else "", f"The {C} went {w}-{l} this week, outscoring opponents {rs}-{ra}." if rs > ra else
                 f"The {C} went {w}-{l} this week, outscored {ra}-{rs}." if ra > rs else
                 f"The {C} went {w}-{l} this week, with {rs} runs scored and {ra} allowed.",
                 f"{cap(an(w))} {w}-{l} week for the {C}, who scored {rs} and allowed {ra}.",
                 f"The {C}: {w}-{l} this week, {rs} runs scored, {ra} allowed.",
                 f"It was {an(w)} {w}-{l} week for the {C} ({rs} scored, {ra} allowed).",
                 f"This week: {w}-{l} for the {C}, who scored {rs} and gave up {ra}.",
                 f"The week's record: {w}-{l}. The {C} scored {rs} and allowed {ra}.")
    if spot:
        first += f" At {x.record(t)}, they're {spot}."
    blocks = [("p", first)]
    # who's hot and cold: this season's lines against the week's backup
    then_save = x.save.get("week") or prev
    if then_save and not 3 <= x.today - max((g["day"] for g in then_save["games"] if g["played"]), default=0) <= 8:
        then_save = None  # (saves further apart than a week: nothing said of "this week")
    hot, cold = [], []
    if then_save and c.get("stats"):
        then = N.season_stats(then_save, x.db) or {}
        now = c["stats"]
        if then.get("year") == now.get("year"):
            for k, st in now.get("bat", {}).items():
                if st.team != t:
                    continue
                d = collections.Counter(st)
                d.subtract(then.get("bat", {}).get(k, {}))
                pa = d["ab"] + d["bb"] + d.get("sf", 0)
                if pa < 12 or not d["ab"]:
                    continue
                ops = (d["h"] + d["bb"]) / pa + d["tb"] / d["ab"]
                line = f"{d['h']}-for-{d['ab']}" + (f", {num(d['hr'])} homer{'s' if d['hr'] != 1 else ''}"
                                                    if d["hr"] else "") + (f", {d['rbi']} RBI" if d["rbi"] else "")
                hot.append((ops, k, line))
            for k, st in now.get("pit", {}).items():
                if st.team != t:
                    continue
                d = collections.Counter(st)
                d.subtract(then.get("pit", {}).get(k, {}))
                if d["outs"] >= 15:
                    era = 27 * d["er"] / d["outs"]
                    line = (f"{d['w']}-{d['l']}, " if d["w"] or d["l"] else "") + \
                        f"{ip(d['outs'])} innings, {num(d['er'])} earned run{'s' if d['er'] != 1 else ''}"
                    cold.append((era, k, line))
    hot.sort(reverse=True)
    lines = []
    if hot:
        lines += [f"{x.name(k)}: {line}" for _, k, line in hot[:2] if _ >= 0.850]
    if cold:
        best_p = min(cold)
        if best_p[0] <= 3.0:
            lines.append(f"{x.name(best_p[1])}: {best_p[2]}")
    if lines:
        blocks.append(("h", "Hot"))
        blocks.append(("ul", lines))
    slump = [z for z in hot if z[0] < 0.500]
    if slump:
        _, k, line = min(slump)
        blocks.append(("h", "Cold"))
        blocks.append(("p", pick(seed + "c", f"{x.name(k)} went {line} and is looking for a spark.",
                                 f"A quiet week for {x.name(k)}: {line}.", f"{x.name(k)} struggled: {line}.", f"{x.name(k)} had a rough week: {line}.", f"It wasn't {x.name(k)}'s week: {line}.",
                                 f"{x.name(k)} cooled off: {line}.")))
    # a new spot: a regular who started two or more games this week away from the position he's listed at
    away = []
    starts = collections.Counter()
    for g in mine:
        o = ((x.c.get("box") or {}).get(N.game_key(g)) or {}).get("order", {}).get(t) or {}
        for k, code in o.items():
            starts[(k, code)] += 1
    for (k, code), n in starts.most_common():
        home = N.listed_code(x.db, k)
        if n >= 2 and code in N.POS_PLACE and code != 9 and home in range(1, 9) and code != home \
                and not ({code, home} <= {6, 7, 8}) and k not in [a_ for a_, _, _ in away]:
            away.append((k, code, n))
    if away:
        blocks.append(("h", "New spots"))
        blocks.append(("ul", [pick(f"{k}{code}{wk}ns", f"{x.name(k)} started {num(n)} games at {N.POS_PLACE[code]}, away "
                                                       f"from his usual {N.POS_PLACE[N.listed_code(x.db, k)]}.",
                                   f"{x.name(k)}, usually at {N.POS_PLACE[N.listed_code(x.db, k)]}, made {num(n)} starts "
                                   f"at {N.POS_PLACE[code]}.", f"{x.name(k)} played {N.POS_PLACE[code]} in {num(n)} starts this week; he's usually at {N.POS_PLACE[N.listed_code(x.db, k)]}.",
                                   f"{num(n).capitalize()} starts at {N.POS_PLACE[code]} for {x.name(k)}, who normally plays {N.POS_PLACE[N.listed_code(x.db, k)]}.",
                                   f"{x.name(k)} moved to {N.POS_PLACE[code]} for {num(n)} starts; he's usually at {N.POS_PLACE[N.listed_code(x.db, k)]}.",
                                   f"Off his usual {N.POS_PLACE[N.listed_code(x.db, k)]}, {x.name(k)} started {num(n)} games at {N.POS_PLACE[code]}.")
                              for k, code, n in away[:3]]))
    # moves and injuries this week
    news_ = [s_ for s_ in c.get("stories", []) if s_["kind"] in ("Trade", "Roster move", "Injury", "Return", "Suspension")
             and x.org(t) in s_.get("teams", []) and s_["day"] > since]
    if news_:
        blocks.append(("h", "Moves and injuries"))
        blocks.append(("ul", [s_["head"] for s_ in sorted(news_, key=lambda s_: -s_["day"])[:6]]))
    # the week ahead
    ahead = sorted((g for g in x.save["games"] if not g["played"] and t in (g["home"], g["away"])
                    and g["day"] <= x.today + 8), key=lambda g: (g["day"], g.get("dh", 1)))
    if ahead:
        series, cur = [], None
        for g in ahead:
            opp = g["away"] if g["home"] == t else g["home"]
            if cur and cur[0] == opp and cur[1] == (g["home"] == t):
                cur[2] += 1
            else:
                cur = [opp, g["home"] == t, 1, g["day"]]
                series.append(cur)
        bits = [f"{'vs. the ' + x.club(opp) if home else 'at ' + x.city(opp)} ({x.record(opp)}, {num(n)} "
                f"game{'s' if n > 1 else ''})"
                for opp, home, n, _ in series[:4]]
        txt = "Next: " + "; ".join(bits) + "."
        up = [g for g in ahead][:3]
        pp = N.probable_pitchers(x.save, c.get("box") or {}, up, {h["player"] for h in x.save.get("hurt", [])})
        starters = [x.name(pp[N.game_key(g)][t]) for g in up if t in pp.get(N.game_key(g), {})]
        if starters:
            txt += f" Lined up to start: {listed(starters)}."
        blocks.append(("h", "The week ahead"))
        blocks.append(("p", txt))
    head = pick(seed + "h", f"{C} notebook: {an(w)} {w}-{l} week", f"{C} notebook, week {wk + 1}",
                f"Inside the {C}: {w}-{l} this week", f"{C} week in review: {w}-{l}", f"{C} notebook: {w}-{l} and what's next",
                f"The {C}' week: {w}-{l}" if C.endswith(("s", "Sox")) else f"The {C}'s week: {w}-{l}")
    body = first
    return [(("Notebook", head, "Your club's week: results, who's hot, moves and what's next.", x.today, [t],
              [k for _, k, _ in hot[:2]], blocks), head, body, N.WEIGHTS["week"] * 1.2)]


# ---- a trade -------------------------------------------------------------------------------------------------------
def verb_line(x, k, line, present=False):
    """ "is hitting .285 with ...", "is 8-5 with ...", "has 21 saves ...", in the past for an earlier season's (and
    after the season, unless the story's told as of a day in it: present)"""
    past = line[-8:-4] == " in " and line[-4:].isdigit() or (x.final and not present) or \
        bool(x.stats.get("last_season"))  # (in the spring, the numbers are last season's)
    if not x.is_pitcher(k):  # (the verb varied by player and line, the same each time for the same one)
        i = zlib.crc32(f"{k}{line}".encode()) % 3
        return (("hit ", "batted ", "hit ")[i] if past else ("is hitting ", "is batting ", "has hit ")[i]) + line
    if line[0].isdigit() and "-" in line.split(" ")[0]:
        return ("went " if past else "is ") + line
    return ("had " if past else "has ") + line


HELP = {"SP": "rotation help", "RP": "bullpen help", "C": "help behind the plate", "1B": "help at first base",
        "2B": "help in the middle infield", "SS": "help in the middle infield", "3B": "help at third base",
        "LF": "help in the outfield", "CF": "help in the outfield", "RF": "help in the outfield"}


def outlook(x, k, seed=""):
    """What to expect from a young player who isn't established yet (26 or younger, three big-league seasons or
    fewer), by his value against the big leagues' regulars (a quarter of them under 0.38, half 0.54, a quarter over
    0.72): "" for anyone else"""
    age = x.age(k) or 30
    if age > 26 or x.service(k) > 3:
        return ""
    v = x.value(k)
    role = x.role(k)[0]
    up = x.in_majors(k)
    what = ("a starter in a big-league rotation" if role == "SP" else "a late-inning reliever" if role == "RP" else
            f"an everyday {x.describe(k)}")
    soon = "" if up else pick(seed + "w", " within a year or two", " soon", "", " before long", " in a year or so", "")
    sd = f"{seed}{k}u"
    if not up:  # (a minor leaguer: his level, his age for it, how he's doing there and the prospect flag)
        rows = [r for r in x.save["history"].get(k, []) if r["year"] == x.year and r["stats"]
                and r["team"] >= len(x.db.franchises)]
        if rows:
            bat, pit = collections.Counter(), collections.Counter()
            for r in rows:
                (bat if r["batter"] else pit).update(r["stats"])
            where = x.db.farm(x.db.team_at(max(rows, key=lambda r: sum(r["stats"].values()))["team"])) or ""
            level = 2 if "(AAA)" in where else 1 if "(AA)" in where else 0
            score = level + (2 if age <= 22 else 1 if age == 23 else 0 if age == 24 else -1)
            perf = 0  # (how he's doing there: +1 well, -1 not)
            if x.is_pitcher(k) and pit.get("outs", 0) >= 60:
                era = 27 * pit["er"] / pit["outs"]
                perf = 1 if era <= 3.0 else -1 if era >= 5.0 else 0
            elif bat.get("ab", 0) >= 100:
                rate = (bat["h"] + 1.5 * bat["hr"]) / bat["ab"]
                perf = 1 if rate >= 0.36 else -1 if rate <= 0.27 else 0
            score += perf
            score += 2 if x.db.players.get(k, {}).get(43) == "1" else 0
            score += 1 if v >= 0.35 else 0
            if age >= 26:
                return pick(sd, f"At {age}, time is running short for him to become more than depth.",
                            "He's still in the minors at that age; the window is closing.",
                            "At this point, he's more of a fill-in than a future piece.", "The clock is ticking on his chances.",
                            "He's running out of time to break through.",
                            "He's a depth piece at this stage of his career.")
            if score >= 3:
                return pick(sd, f"He's one of the better prospects in the deal and could be {what}{soon}.",
                            f"He's a real prospect; {what}{soon} isn't a stretch.",
                            f"He's the kind of prospect clubs hate to give up, with a future as {what}.",
                            f"Scouts like him a lot; he could be {what}{soon}.",
                            f"He has a real future, as {what}{soon}.",
                            f"There's a lot to like; he could be {what}{soon}.")
            if score >= 1:
                return pick(sd, f"He's a prospect worth watching, with a shot at being {what}.",
                            ("He's young for his level and holding his own, which is a good sign." if perf >= 0 else
                             "He's young for his level, and the numbers should come.")
                            if age <= 20 + level else f"He's a few years away, but he could be {what}.",
                            f"He's a few years away, but he could be {what}.",
                            "He's a project, but there's something to work with." if perf <= 0 else
                            "He's producing at his level, and that gets noticed.",
                            f"Give him time; he could be {what}.", f"There's a path to being {what} for him.")
            return pick(sd, "He's more organizational depth than prospect.", "He's a long shot to be more than depth.",
                        "He's more of a throw-in than a centerpiece.", "Don't expect to see him in the big leagues "
                                                                               "soon.",
                        "He's filler for the farm system.", "He's an extra body in the deal.")
    if v >= 0.72:
        return pick(sd, f"He projects as {what}{soon}, and maybe more.", f"He has the look of {what} for years to come.",
                    f"Scouts see {what}{soon}, with room to grow." if age <= 24 else
                    f"He looks like {what}{soon}.", f"He should be {what}{soon}.", f"The tools say {what}{soon}.",
                    f"Everything points to him becoming {what}{soon}.")
    if v >= 0.5:
        return pick(sd, f"He could be {what}{soon}.", f"Expect him to compete for a regular job{soon}.",
                    f"He has a real shot at being {what}.", f"He's close to being {what}.",
                    f"With some development, he could be {what}.",
                    f"He's on track to be {what}{soon}.")
    if v >= 0.35:
        return pick(sd, "He projects as a useful big-leaguer, more role player than star.",
                    "The ceiling looks like a bench or depth role.", "He's more depth than difference-maker.",
                    "He's a useful part, not a cornerstone.", "Think of him as a role player.",
                    "He looks like a useful piece, not a star.")
    if age >= 25 and not up:
        return f"At {age}, time is running short for him to become more than depth."
    return pick(sd, "For now he's organizational depth.", "He's a long shot to be more than depth.",
                "He's a depth piece.", "He's roster filler for now.", "He's an organizational player.",
                "He fills out a roster.", "Depth, and not much more for now.")


def skills_note(x, k, seed, used=None):
    """What kind of player he is, from his ratings in the save, in words (no numbers): a hitter's platoon split, power
    or contact, speed; a pitcher's velocity, command, repertoire. One or two sentences, or "" """
    used = used if used is not None else set()
    out = []

    def say(tag, *opts):
        n_ = zlib.crc32(f"{seed}{k}{tag}".encode()) % len(opts)
        o = next((opts[(n_ + j) % len(opts)] for j in range(len(opts)) if opts[(n_ + j) % len(opts)] not in used),
                 opts[n_])
        used.add(o)
        out.append(o)
    if x.is_pitcher(k):
        r = (x.save.get("pitch_ratings") or {}).get(k)
        if not r:
            return ""
        ctl, vel = r["fb"]
        ov = r.get("overall") or [sum(q) / 2 for q in r["pitches"]]  # (each pitch's overall, as the card shows it)
        good = sum(1 for o_ in ov if o_ >= 80)
        avg_ctl = (ctl + sum(q[0] for q in r["pitches"])) / (1 + len(r["pitches"]))
        knuckle = 3 in (r.get("types") or [])  # (a knuckleballer: his fastball's numbers say little about him)
        if knuckle:
            say("k", "He's a knuckleballer.", "He lives on the knuckleball.", "The knuckleball is his game.",
                "Hitters have to deal with his knuckleball, and so do his catchers.",
                "He throws a knuckleball, and on its good days nobody can hit it.",
                "He's one of the few who throw the knuckleball.")
        elif vel >= 97:
            say("v", "He throws as hard as anyone in the game.", "He brings real heat.",
                "His fastball is among the hardest in the league.", "He can light up the radar gun.",
                "His fastball has elite velocity.",
                "Few pitchers throw harder.")
        elif vel <= 86 and avg_ctl >= 84 and not knuckle:
            say("f", "He gets by on command rather than velocity.", "He's a finesse pitcher who lives on the corners.",
                "He won't blow anyone away, but he locates.", "He pitches with precision, not power.",
                "He wins with location, not velocity.", "He hits his spots instead of overpowering hitters.")
        if knuckle:
            pass
        elif avg_ctl >= 88 or ctl >= 92:
            say("c", "He has pinpoint command.", "He rarely misses his spot.", "His control is outstanding.",
                "He doesn't walk many.", "He puts the ball where he wants it.",
                "He paints the corners.")
        elif avg_ctl <= 64:
            say("c", "Command can be a problem for him.", "He doesn't always know where the ball is going.",
                "Walks can get him in trouble.", "His control comes and goes.",
                "He can lose the strike zone.", "Free passes are his weakness.")
        # (pitch types by the game's lists: 3 Wakefield's, Niekro's, Wilhelm's; 4 Spahn's, Marichal's, Mecir's; 9
        # Rivera's, Maddux's, Buehrle's; 11 Nomo's, Hasegawa's, Trachsel's; 13 Halladay's, Palmer's, Paige's; 14 the slurve
        # (the Trade Players cards of Clement, Bradford and Fuentes, 2009 save))
        named = {1: "changeup", 2: "curveball", 3: "knuckleball", 4: "screwball", 5: "sinker", 6: "slider",
                 7: "splitter", 8: "two-seam fastball", 9: "cutter", 10: "circle change", 11: "forkball",
                 12: "knuckle curve", 13: "palmball", 14: "slurve"}
        best_ = max(((o_, ty) for o_, ty in zip(ov, r.get("types") or [])), default=(0, 0))
        if best_[0] >= 85 and named.get(best_[1]) and not (knuckle and best_[1] == 3):
            pn_ = named[best_[1]]
            say("x", f"His {pn_} is a real weapon.", f"He has a plus {pn_}.", f"Hitters have trouble with his {pn_}.",
                f"The {pn_} is his best pitch, and it's a good one.",
                *([f"His out pitch is the {pn_}.", f"He gets a lot of outs with his {pn_}."]
                  if best_[1] not in (5, 8) else [f"His {pn_} gets a lot of ground balls."]))
        if x.role(k)[0] == "SP" and r.get("stamina"):
            if r["stamina"] >= 92:
                say("t", "He can pitch deep into games.", "He'll give you innings.", "Stamina is a strength.",
                    "He saves the bullpen.", "He's built to go seven or eight innings.", "He's a horse.")
            elif r["stamina"] <= 60:
                say("t", "He doesn't go deep into games.", "Expect five or six innings from him, not more.",
                    "Stamina is a question for a starter.", "He tends to run out of gas early.",
                    "The bullpen will see plenty of work behind him.", "He's more of a five-and-dive starter.")
        if good >= 3:
            say("r", "He has a deep repertoire to work with.", "He can beat hitters with several pitches.",
                "Few pitchers have as many weapons.", "He has more than one way to get you out.", "He mixes in plenty of pitches.", "He can throw anything in any count.")
        elif (not r["pitches"] or max(ov) < 70) and not knuckle:
            say("r", "He leans heavily on his fastball.", "It's mostly fastballs with him.",
                "His secondary stuff needs work.", "He needs a better second pitch.", "He's mostly a one-pitch pitcher.",
                "Without a reliable second pitch, he's predictable.")
        if not out and not knuckle and zlib.crc32(f"{seed}{k}mid".encode()) % 2:  # (nothing stands out: now and then, say so)
            say("m", "He doesn't overpower anyone, but he competes.", "He's a solid arm without one standout pitch.",
                "There's nothing flashy about his stuff; he gets by on mixing it up.",
                "He's a steady, if unspectacular, pitcher.", "His stuff is about average across the board.", "He gets by on guile more than stuff.")
        return " ".join(out[:2])
    r = (x.save.get("ratings") or {}).get(k)
    if not r:
        return ""
    cl, pl, cr, pr = r
    v_l, v_r = (cl + pl) / 2, (cr + pr) / 2
    con, pow_ = 0.3 * cl + 0.7 * cr, 0.3 * pl + 0.7 * pr
    if v_l - v_r >= 15 and v_l >= 85:
        say("p", "He's an elite hitter against left-handed pitching.", "Left-handers have a hard time with him.",
            "He punishes left-handed pitching.", "He's a lefty-killer.", "Left-handed pitchers don't want to see him.", "Lefties have no answer for him.")
    elif v_l - v_r >= 12:
        say("p", "He's at his best against left-handers.", "Most of his damage comes against left-handed pitching.",
            "He hits left-handers better than right-handers.", "Left-handed pitching brings out his best.", "He's a weapon against lefties.", "Southpaws bring out the best in him.")
    elif v_r - v_l >= 15:
        say("p", "He does his damage against right-handers; lefties give him more trouble.",
            "He's much better against right-handed pitching.", "Left-handed pitching is his weak spot.",
            "He's at his best against right-handers.", "Lefties have been his problem.", "He needs a platoon partner against lefties.")
    if not out and abs(v_l - v_r) <= 4 and min(v_l, v_r) >= 75:
        say("p", "He hits lefties and righties alike.", "There's no platoon split with him.",
            "It doesn't matter which side the pitcher throws from.", "He doesn't need to be platooned.",
            "He handles left-handers and right-handers equally well.", "Lefty or righty, he hits.")
    if con >= 85 and pow_ >= 85:
        say("w", "He's a complete hitter: he hits for average and power.", "He can beat you with contact or with "
            "power.", "There's no easy way to pitch to him.", "He's as complete a hitter as there is.", "He has no real weakness at the plate.", "He hits for average and power, and does both well.")
    elif pow_ >= 90:
        say("w", "He has light-tower power.", "His power is as good as anyone's.", "He has some of the best raw "
            "power in the game.", "Few hitters can match his power.", "He can hit it out of any park.", "His home run power is elite.")
    elif con >= 90:
        say("w", "He has excellent bat-to-ball skills.", "He rarely swings and misses.", "He's one of the best pure "
            "hitters in the game.", "He puts the bat on the ball as well as anyone.", "He almost never strikes out.", "He's a tough out who always puts it in play.")
    elif pow_ - con >= 12 and pow_ >= 80:
        say("w", "He's a power bat first.", "The power is what stands out.", "He's in the lineup for his power.",
            "He's a slugger.", "He hits for power more than average.", "His value is in the long ball.")
    elif con - pow_ >= 14 and con >= 85:
        say("w", "He's a contact hitter more than a slugger.", "He gets on base by putting the ball in play, not by "
            "hitting it out.", "His game is contact, not power.", "He's a good contact hitter.",
            "He makes a lot of contact.", "He's a line-drive hitter.")
    elif pow_ >= 75 and con <= 55:
        say("w", "It's an all-or-nothing swing.", "He'll hit it a long way, but he swings and misses a lot.",
            "There's power there, and strikeouts with it.", "When he connects, it goes a long way. He doesn't always "
            "connect.", "He's a boom-or-bust hitter.", "Big power, a lot of strikeouts.")
    elif con >= 70 and pow_ <= 40:
        say("w", "He's a slap hitter with little power.", "Don't expect home runs from him.",
            "He sprays singles; the power isn't there.", "He's a singles hitter.",
            "He puts the ball in play, but not over the fence.", "Power isn't part of his game.")
    elif con <= 45 and pow_ <= 45:
        d0 = defense_note(x, k)
        if d0 in ("elite", "range", "catcher", "arm"):
            say("w", "He's in the lineup for his glove.", "The glove is ahead of the bat.",
                "He's a defense-first player.", "He earns his keep in the field, not at the plate.",
                "Whatever he hits is a bonus.", "His glove keeps him in the lineup.")
        else:
            say("w", "The bat is a question.", "He doesn't hit much.", "Offense isn't his game.",
                "He's a weak hitter.", "The bat holds him back.", "He's an easy out too often.")
    n_bat = len(out)
    d = defense_note(x, k)
    if d:
        say("d" + d, *DEFENSE_LINES[d])
    sp_ = (x.save.get("speeds") or {}).get(k, 0)
    fr = (x.save.get("fielding") or {}).get(k)
    if sp_ >= 97:
        say("s", "He might be the fastest player in the game.", "He can fly.",
            "His speed is elite, among the best in baseball.", "Nobody gets from first to third faster.", "He's a game-changer on the bases.", "Few can match his speed.")
    elif sp_ >= 92:
        if fr and fr[5] >= 80 and fr[6] >= 80:
            say("s", "He can really run, and he knows what to do on the bases.", "His speed is a weapon, and he uses "
                "it: he'll steal and take the extra base.", "He's one of the fastest players around, and a smart "
                "baserunner too.", "He's fast and knows how to use it.", "Elite speed, and he runs the bases well.",
                "He'll steal, and he takes the extra base.", "He's a threat every time he's on base.")
        else:
            say("s", "He can really run.", "His speed is a weapon.", "He's one of the fastest players around.",
                "He's a blur on the bases.", "Speed is his best tool.", "He's very fast.")
    elif fr and fr[6] >= 85 and fr[5] >= 70:
        say("b", "He's a smart, aggressive baserunner.", "He takes the extra base whenever he can.",
            "He runs the bases well.", "He's an instinctive baserunner.", "He's a heads-up runner.", "He's smart on the bases.")
    elif 82 <= sp_ < 92 and not (fr and fr[6] <= 30):
        say("s", "He has good speed.", "He runs well.", "He's quick, and it shows on the bases.",
            "He has above-average speed.", "He can steal a base when they need one.", "He moves well.")
    elif fr and fr[6] <= 15 and fr[5] >= 50 and sp_ >= 50:  # (runs often, runs badly)
        say("b", "He makes mistakes on the bases.", "He isn't a smart baserunner.",
            "His baserunning costs him at times.", "He runs into outs.", "He's aggressive on the bases, sometimes too "
            "aggressive.", "He gets caught too often.")
    elif sp_ and sp_ <= 38:
        say("s", "He's slow.", "Speed isn't part of his game.", "He's a station-to-station runner.",
            "He won't beat out many ground balls.", "He's one of the slower runners around.", "He's not a threat to run.")
    if not out and zlib.crc32(f"{seed}{k}mid".encode()) % 2:  # (no tool stands out: now and then, said plainly)
        if 55 <= con <= 80 and 50 <= pow_ <= 80:
            say("m", "He's a solid hitter without a standout tool.", "He does a little of everything at the plate.",
                "There's nothing flashy about his bat, but nothing missing either.",
                "He's an average hitter, for better or worse.", "He won't carry a lineup, but he won't sink one.", "He's a middle-of-the-pack bat.")
        elif fr and 60 <= fr[0] <= 75 and not x.is_pitcher(k):
            say("m", "He's a steady glove.", "He's dependable in the field, if not spectacular.",
                "He makes the routine plays.", "He's an average defender.", "He's solid with the glove.", "He won't hurt you in the field.")
    if fr and fr[4] <= 20:
        say("h", "Staying on the field has been a question for him.", "Durability is a concern.",
            "Injuries are a worry with him.", "Keeping him healthy is the question.", "He's injury-prone.", "His health is a question mark.")
    elif fr and fr[4] >= 90:
        say("h", "He's durable; he's in the lineup every day.", "He rarely misses a game.", "He's built to play every day.",
            "He's an iron man.", "Durability is one of his strengths.", "He hardly ever needs a day off.")
    spots = N.second_spots(x.db, k)
    lab = N.second_label(x.db, k)
    if spots and lab in ("IF", "UT", "OF") and zlib.crc32(f"{seed}{k}ver".encode()) % 2:
        say("v", {"IF": "He can play anywhere in the infield.", "UT": "He can play just about anywhere.",
                  "OF": "He can play all three outfield spots."}[lab],
            {"IF": "His versatility in the infield is a plus.", "UT": "He's a true utility man.",
             "OF": "He's comfortable anywhere in the outfield."}[lab],
            {"IF": "He gives a manager options around the infield.", "UT": "He can fill in all over the field.",
             "OF": "He gives a manager options in the outfield."}[lab])
    return " ".join(out[:max(2, min(3, n_bat + 1))])


# (the Fielding / Running page in words: an elite glove, a big arm, a catcher runners respect, a liability ...)
DEFENSE_LINES = {
    "elite": ("He's an elite defender.", "His glove is a real asset.", "He's one of the best defenders at his position.",
              "He takes hits away with his glove.", "He's a Gold Glove-caliber defender.",
              "He's a plus defender, and then some."),
    "range": ("He covers a lot of ground.", "His range stands out.", "He gets to balls most players don't.",
              "He has plus range.", "Not much gets by him."),
    "arm": ("He has a cannon for an arm.", "Few players have a stronger arm.", "His arm is a weapon.",
            "Runners don't take chances on his arm."),
    "catcher": ("Runners think twice about stealing on him.", "He controls the running game.",
                "He shuts down the running game with his arm.", "He throws out base stealers.",
                "Teams don't run on him."),
    "wild": ("His throws can be an adventure.", "His throwing accuracy is a weak spot.",
             "His arm is strong, but the throws aren't always on target.", "He can be erratic with his throws."),
    "strong": ("He has a strong, accurate arm.", "His arm is an asset.", "He throws well.",
               "He has a plus arm."),
    "accurate": ("His throws are right on the money.", "He rarely makes a bad throw.", "His throwing is accurate.",
                 "His throws are on target."),
    "weak": ("His arm is below average.", "Runners take the extra base on his arm.", "His arm is a weakness.",
             "He doesn't have much of an arm."),
    "weak_c": ("Runners like to test his arm.", "He has trouble throwing out base stealers.",
               "Teams run on him.", "Base stealers go on him."),
    "slow_glove": ("He doesn't get to many balls.", "His range is limited.", "Balls get by him that others reach.",
                   "He's a liability in the field."),
    "poor": ("Defense isn't his strength.", "His glove is a liability.", "He's below average in the field.",
             "He's a poor defender.", "The defense is a problem."),
    "bat": ("He's in the lineup for his bat, not his glove.", "He won't win any awards for his defense.",
            "The glove is the weak part of his game.", "His bat has to carry his glove.",
            "He's a bat-first player."),
}


def defense_note(x, k):
    """His defense in a word, from the save's Fielding / Running ratings and his position: "elite", "range", "arm",
    "catcher", "wild", "poor", "bat", or None (an ordinary glove says nothing)"""
    fr = (x.save.get("fielding") or {}).get(k)
    if not fr or x.is_pitcher(k):
        return None
    fld, rng, arm, acc = fr[:4]
    pos = x.db.pos(k)
    role = x.role(k)[0]
    spot = role if role in ("C", "1B", "2B", "3B", "SS", "LF", "CF", "RF") else pos
    if spot == "DH":
        return None
    if spot == "C":
        if arm >= 85 and acc >= 80:
            return "catcher"
        if arm <= 45:
            return "weak_c"
        if fld <= 40:
            return "poor"
        if acc <= 30:
            return "wild"
        return "elite" if fld >= 85 else None
    if fld >= 85 and rng >= 80:
        return "elite"
    if rng >= 85 and spot in ("SS", "2B", "CF"):
        return "range"
    if arm >= 90 and spot in ("RF", "3B", "SS", "CF"):
        return "arm"
    if arm <= 40 and spot in ("RF", "3B", "SS", "CF"):
        return "weak"
    if 80 <= arm < 90 and acc >= 80 and spot in ("RF", "3B"):
        return "strong"
    if acc >= 90 and spot in ("SS", "3B", "2B", "CF", "RF"):
        return "accurate"
    if rng <= 40 and spot in ("SS", "2B", "CF"):
        return "slow_glove"
    if fld <= 40:
        pl = x.plus(x.stats.get("bat", {}).get(k), False) if x.stats else None
        return "bat" if spot in ("1B", "LF") and (pl or 0) >= 105 else "poor"  # (his bat has to be worth it)
    if acc <= 30 and arm >= 60 and spot in ("SS", "3B"):
        return "wild"
    return None


def pay_ranks(x):
    """{key: (value rank, pay rank)} among the big-leaguers under contract, each 0..1: a contract against the player"""
    if "_pay_ranks" in x.__dict__:
        return x._pay_ranks
    keys = [k for i, ks in x.save["rosters"].items() if i < len(x.db.franchises) for k in ks]
    vals = sorted(x.value(k) for k in keys)
    pays = sorted(x.pay(k)[0] for k in keys)
    out = {}
    if vals and pays:
        for k in keys:
            out[k] = (bisect.bisect_left(vals, x.value(k)) / len(vals), bisect.bisect_left(pays, x.pay(k)[0]) / len(pays))
    x._pay_ranks = out
    return out


def money_note(x, tr, buyer, seller, seed):
    """The money in a deal, when it matters: a club shedding a big contract for little back (a salary dump, at least
    in part), a contract that's more than the player is worth (a drawback for the club taking it on), or a lot of
    salary changing hands. A sentence or two, or "" """
    ranks = pay_ranks(x)
    out = []

    def years_left(k):
        pay, yrs = x.pay(k)
        return yrs
    for side, other in ((seller, buyer), (buyer, seller)):
        T, O = x.club(side["team"]), x.club(other["team"])
        sent = sorted(side["gave"], key=lambda k: -x.pay(k)[0])
        if not sent:
            continue
        k = sent[0]
        pay, yrs = x.pay(k)
        back = sum(x.pay(q)[0] for q in side["got"])
        vr, pr_ = ranks.get(k, (0.5, 0.5))
        if pay >= 5_000_000 and pr_ - vr >= 0.3 and back <= 0.4 * pay:
            more = f", and {N.money(pay * (yrs - 1))} more after this season" if yrs > 1 else ""
            out.append(pick(seed + f"d{side['team']}",
                            f"For the {T}, it's partly about money: {x.last(k)}'s {N.money(pay)} salary goes with him"
                            f"{more}.",
                            f"Call it a salary dump, at least in part: the {T} shed {N.money(pay)} this year{more}.",
                            f"The {T} also get out from under {x.last(k)}'s contract: {N.money(pay)} a year"
                            + (f" through {x.cyear + yrs - 1}." if yrs > 1 else "."),
                            f"Money is part of it: the {T} save {N.money(pay)} this year{more}.",
                            f"Moving {x.last(k)} frees up {N.money(pay)} for the {T}{more}.",
                            f"The {T} cut {N.money(pay)} from the payroll in the deal{more}."))
            break
    if not out:
        got = sorted(buyer["got"], key=lambda k: -x.pay(k)[0])
        if got:
            k = got[0]
            pay, yrs = x.pay(k)
            vr, pr_ = ranks.get(k, (0.5, 0.5))
            if pay >= 6_000_000 and pr_ - vr >= 0.35 and yrs >= 2:
                out.append(pick(seed + "dr", f"The catch is the contract: {x.last(k)} is owed {N.money(pay)} a year "
                                             f"through {x.cyear + yrs - 1}, a lot for a player at his level.",
                                f"His salary is a drawback: {N.money(pay)} a year through {x.cyear + yrs - 1}, more "
                                "than his play is worth right now.",
                                f"The {x.club(buyer['team'])} are taking on a pricey contract, {N.money(pay)} a year "
                                f"through {x.cyear + yrs - 1}.",
                                f"There's risk in the money: {N.money(pay)} a year through {x.cyear + yrs - 1}.",
                                f"The {x.club(buyer['team'])} are paying for more than they're getting: {N.money(pay)} a year "
                                f"through {x.cyear + yrs - 1}.", f"That contract ({N.money(pay)} a year through {x.cyear + yrs - 1}) "
                                "could become a burden."))
    if not out:
        net = sum(x.pay(k)[0] for k in buyer["got"]) - sum(x.pay(k)[0] for k in buyer["gave"])
        if abs(net) >= 4_000_000:
            T = x.club(buyer["team"] if net > 0 else seller["team"])
            out.append(pick(seed + "dn", f"The {T} take on about {N.money(abs(net))} in salary this season.",
                            f"Money changes hands, too: the {T} add about {N.money(abs(net))} to this season's payroll.",
                            f"The {T}' payroll goes up about {N.money(abs(net))} this season." if T.endswith(("s", "Sox")) else
                            f"The {T}'s payroll goes up about {N.money(abs(net))} this season.",
                            f"It costs the {T} about {N.money(abs(net))} more this season.",
                            f"The {T} are adding about {N.money(abs(net))} in salary.",
                            f"Financially, the {T} pick up about {N.money(abs(net))} this season."))
    return " ".join(out)


PAST_NOTE = (("It's been ", 'It was '), ("It's ", 'It was '),
             ("He's never been", "He'd never been"), ("He's having a", 'He had a'),
             ("He's playing at a level he's never", "He played at a level he'd never"), ("It tops anything he's done", "It topped anything he'd done"),
             ("That's a career year", 'It was a career year'), ("He's well ahead", 'He finished well ahead'),
             ("He's outdoing", 'He outdid'), ('This is the year everything is clicking', 'It was the year everything clicked'),
             ("He hasn't been", "He wasn't"), ("He's fallen short", 'He fell short'),
             ("He hasn't found", 'He never found'), ("He's bounced back", 'He bounced back'),
             ("he's back to", 'he got back to'), ('looks like', 'looked like'),
             ("He's put", 'He put'), ("He's been", 'He was'),
             ("it's a typical", 'it was a typical'), ("That's ", 'That was '),
             ("He's a little below", 'He finished a little below'), ("He's running", 'He ran'),
             ("he's having the", 'he had the'), ("he's having a", 'he had a'),
             ("he's never been", "he'd never been"), ("he's well ahead", 'he finished well ahead'),
             ('is a memory', 'was a memory'), ('has been anything but', 'was anything but'),
             ("He hasn't had", "He didn't have"), ('Nothing has gone right', 'Nothing went right'),
             ('compares to this', 'compared to it'), ('this one has been anything', 'this one was anything'),
             ("He's outdone", 'He outdid'), ('has been fixed', 'was fixed'),
             ('are behind him', 'were behind him'), ("this season hasn't been", "this season wasn't"),
             ('This season is a different story', 'This season was a different story'), ('this is more like it', 'this was more like it'),
             ("He's playing", 'He played'), ('what he usually gives', 'what he usually gave'),
             ("he's always been", "he'd always been"), ("He's a notch", 'He was a notch'),
             ("He's just a little", 'He was just a little'), ("He's a different player", 'He was a different player'))


def past_note(note):
    """A career note ("It's a career year.") about a season that's over: in the past tense"""
    for a_, b_ in PAST_NOTE:
        note = note.replace(a_, b_)
    return note


def player_paragraph(x, k, club_to, seed):
    """Who he is, how he's playing (as of the deal: in the present), what to expect from a young one and how long the
    club has him"""
    age = x.age(k)
    line = x.line(k, suffix=False)
    desc = x.describe(k)
    art = "an" if desc[0] in "aeiou" else "a"
    who = (f"{x.name(k)}, {an(age)} {age}-year-old {desc}," if age else f"{x.name(k)}, {art} {desc},")
    used = (x.__dict__.get("graded") or {}).setdefault("notes", set()) if x.__dict__.get("graded") is not None \
        else set()  # (the trade's other players' notes: not the same sentence twice in one story)
    if line:
        vl = verb_line(x, k, line, present=True)
        st_ = x.stats.get("pit" if x.is_pitcher(k) else "bat", {}).get(k) or {}
        enough = st_.get("outs", 0) >= 30 if x.is_pitcher(k) else st_.get("ab", 0) >= 40
        pn = x.plus_now(k) if enough and x.in_majors(k) and not line[-4:].isdigit() else ""
        if pn:  # (number first: "...38 RBI, a 160 OPS+"; this season's, in the big leagues, on enough of a sample)
            vl += f", {an(int(pn.split()[0]))} {pn}"
        s = x.turn("pp", seed, f"{who} {vl}.", f"{x.name(k)} {vl}" + (f". He's {age}." if age else "."),
                 f"At {age}, {x.name(k)} {vl}." if age else f"{who} {vl}.",
                 f"{x.name(k)} {vl}." + (f" The {desc} is {age}." if age else ""),
                 (f"At {age}, {desc} {x.name(k)} {vl}." if age else f"{who} {vl}."),
                 f"{x.name(k)}, {age}, {vl}." if age else f"{x.name(k)} {vl}.")
        note = x.career_note(k, seed, used=used)
        if note:
            s += " " + (past_note(note) if x.stats.get("last_season") else note)
        sk = skills_note(x, k, seed, used)
        if sk:
            s += " " + sk
    else:
        s = f"{who} hasn't played in the big leagues this season."
    md = mood_of(x, k)
    if md and x.org(md["team"]) != x.org(club_to):  # (he'd said he wanted to play more: the trade's answer)
        same = x.today and N.day(md["day"]).month == N.day(x.today).month
        mo = N.AP_MONTHS[N.day(md["day"]).month - 1]
        when_ = "earlier this month" if same else f"in {mo}"
        s += " " + _pen_words(md, pick(seed + "md", f"He'd said {when_} that he wasn't happy with his playing time with the "
                                     f"{x.club(md['team'])}; the {x.club(club_to)} should have more of it for him.",
                        f"He'd made it known he wanted to play more, and now he gets a fresh start.",
                        f"{cap(when_)}, he'd said he wanted a bigger role; this deal may give him one.",
                        f"He'd been vocal about wanting to play more with the {x.club(md['team'])}. He gets a new "
                        "start, at least.",
                        f"He'd spoken up {when_} about his playing time. The {x.club(club_to)} should give him more of "
                        "a chance."))
    ahead = outlook(x, k, seed)
    if ahead and age and ahead.startswith(f"At {age}, ") and str(age) in s:  # (his age said once)
        ahead = cap(ahead[len(f"At {age}, "):])
    return s + (" " + ahead if ahead else "") + " " + x.control_text(k)


def grade_blurb(x, side, other, seed, minors=False, avoid=None):
    """A line on a club's grade; never the same line (but for the club's name) as `avoid`, the other side's"""
    t = side["team"]
    g = side["grade"]
    got = sorted(side["got"], key=x.value, reverse=True)
    star = got[0] if got else None
    racing = x.contending(t) and not minors
    city = x.city(t)
    C = cap(city)
    The = f"The {x.club(t)}"  # (a plural verb after it: "The Orioles add ...")
    if g.startswith("A"):
        opts = [f"Clearly a win for {city}.", f"{C} did well here.", f"Hard not to like this one for {city}.",
                f"{The} come out ahead.", f"{C} got the better end of this one.", f"{The} won this trade.",
                f"A good day's work for {city}.", f"{C} should be happy with this one."]
    elif g.startswith("B"):
        if minors:
            opts = [f"It's a depth move for {city}, nothing that changes this season.",
                    f"Nothing flashy, but it makes sense for {city}.",
                    f"Minor leaguers for minor leaguers, at a fair price for {city}.",
                    f"{The} add some farm depth.", f"A fair swap of prospects for {city}.",
                    f"{The} trade from one spot on the farm to fill another.",
                    f"It's a small move for {city}, and a reasonable one.",
                    f"Fair value for {city}; it won't show up in the standings."]
        else:
            opts = [f"{C} paid a fair price" + ((" and got a useful piece for the stretch." if x.trade_day is None else
                                                 f" and got a useful piece {x.when_words(x.trade_day)}.") if racing else
                                                ", with an eye on next season." if star else "."),
                    f"Nothing flashy, but it makes sense for {city}.",
                    f"It's a reasonable deal for {city}" + (" given where they stand." if x.spot(t) else "."),
                    f"{The} get what they wanted without overpaying.",
                    f"It's a sensible move for {city}.", f"Fair value both ways for {city}.",
                    f"Hard to argue with this one from {city}'s side." if not city.startswith("the ") else
                    f"Hard to argue with this one from {x.poss(t)} side."]
    elif g.startswith("C"):
        better = bool(got and side["gave"]) and \
            max(map(x.value, side["gave"])) >= 1.25 * max(map(x.value, side["got"]))
        opts = [f"{C} may have paid a little too much.", f"{C} gave more than they needed to.",
                f"Hard to see what {city} gained" + (" in a race this close." if racing else "."),
                f"{C} gave up the better player here." if better else f"{C} could have done better here.",
                f"Not much of a return for {city}.", f"{The} came out a little behind on this one.",
                f"{C} paid full price, and then some."]
    else:
        opts = [f"This one is tough to defend for {city}.", f"{C} lost this one on paper.",
                f"{C} gave up a lot more than they got.", f"{The} will want this one back.",
                f"A rough deal for {city}.", f"{The} got the short end of this one."]
    # (the line with every name taken out: the other side's line can't be the same but for the names)
    shape = lambda z: re.sub(r"\b[A-Z][a-z.']*(?: [A-Z][a-z.']*)*\b", "", z)
    avoid = {shape(a) for a in ([avoid] if isinstance(avoid, str) else avoid or ())}
    ok = [o for o in opts if shape(o) not in avoid] or opts
    return x.turn("grade" + g[0] + ("m" if minors else ""), seed, *ok)


def grade_reasons(x, side, minors, seed):
    """A sentence or two on why the grade: who's the better player, then what tips it (years of control, age, a spot
    he takes over, a rental) toward the way the grade went. [sentence]"""
    t = side["team"]
    got = sorted(side["got"], key=x.value, reverse=True)
    gave = sorted(side["gave"], key=x.value, reverse=True)
    rel = side["rel"]
    good, bad = rel > 0.08, rel < -0.12
    racing = x.contending(t) and not minors
    star, lost = (got[0] if got else None), (gave[0] if gave else None)
    city = x.city(t)
    out = []

    said = x.__dict__.setdefault("graded", {"names": set(), "lines": set()})  # (in this trade's grades so far)

    def pk(group, sd, *opts):  # (a way of saying it the other club's grade didn't use: by its place in the list)
        taken = said.setdefault(group, set())
        n_ = zlib.crc32(str(sd).encode()) % len(opts)
        i_ = next(((n_ + j) % len(opts) for j in range(len(opts)) if (n_ + j) % len(opts) not in taken), n_)
        taken.add(i_)
        return opts[i_]

    def line(k):  # (his numbers once in the grades: not again, for either club)
        ln = x.short_line(k)
        if not ln or k in said["lines"]:
            return ""
        said["lines"].add(k)
        return f" ({ln})"

    def nm(k):  # (his full name the first time, his last name after)
        if k in said["names"]:
            return x.last(k)
        said["names"].add(k)
        return x.name(k)

    def role_word(k):
        d = x.describe(k)
        return d.split()[-1] if "-handed" in d else d
    def about(k):  # (who he is and his line, the first time; his name after)
        if k in said["lines"]:
            return nm(k)
        said["lines"].add(k)
        age, ln = x.age(k), x.line(k, suffix=False)
        return f"{nm(k)}" + (f", {age}" + ("," if ln else "") if age else "") + (f" who {verb_line(x, k, ln, present=True)}" if ln else "")
    if minors:
        if bad and lost is not None:  # (the grade's line may already say "gave up": the reason says it another way)
            a_l = about(lost)  # (once: about() marks his line as said)
            out.append(pick(seed + "m", f"Heading out: {a_l}.", f"They part with {a_l}.", f"The one they lose is {a_l}.", f"Going the other way: {a_l}.", f"The price: {a_l}.", f"Leaving: {a_l}."))
            if star is not None:
                a_s = about(star)
                out.append(pick(seed + "n", f"Coming back: {a_s}.", f"In return: {a_s}.", f"What they get: {a_s}.", f"They receive {a_s}.", f"Their return: {a_s}.", f"Arriving: {a_s}."))
        elif star is not None and x.line(star, suffix=False):
            said["lines"].add(star)
            out.append(f"{nm(star)}" + (f", {x.age(star)}," if x.age(star) else "") +
                       f" {verb_line(x, star, x.line(star, suffix=False), present=True)}.")
        return [o.replace(" who is ", " who's ") for o in out[:2]]
    # who's the better player (names and lines worked out once: every option below is built)
    peek = lambda k: x.last(k) if k in said["names"] else x.name(k)  # (named only if the line picked names him)
    S = peek(star) if star is not None else ""
    L = peek(lost) if lost is not None else ""
    if star is not None and lost is not None:
        vs, vl = x.value(star), x.value(lost)
        if vs >= vl * 1.25:
            SL = line(star)
            out.append(pk("better", seed + "1", f"{S}{SL} is the best player in the deal.",
                            f"{S} is the better player{SL}.",
                            f"They got the best player in the trade, {S}{SL}.",
                            f"{S}{SL} is the prize here, and they have him.",
                            f"The deal's top talent, {S}{SL}, is theirs."))
        elif vl >= vs * 1.25:
            LL = line(lost)
            out.append(pk("better", seed + "1", f"{L}{LL} is the best player in the deal, and he's the one "
                                         f"{city} gave up.",
                            f"The best player in the deal, {L}{LL}, is going the other way.",
                            f"They gave up the best player in the trade, {L}{LL}.",
                            f"{L}{LL} was the prize, and he's leaving.",
                            f"They lost the better player in {L}{LL}."))
        else:
            out.append(pk("close", seed + "1", f"As players, {S} and {L} are close.",
                            f"On the field, {S} for {L} is close to even.",
                            f"{S} and {L} are about equally good, so neither side wins on talent.",
                            f"{S} and {L} are similar players right now.",
                            f"Talent for talent, it's about a wash."))
    elif star is not None:
        SL = line(star)
        out.append(pick(seed + "0", f"{cap(city)} gave up nothing of note for {S}{SL}.",
                        f"{cap(city)} got {S}{SL} without giving up anyone who matters.",
                        f"The cost for {S}{SL} was next to nothing.", f"{cap(city)} paid almost nothing for {S}{SL}.",
                        f"{S}{SL} came cheap for {city}.", f"{cap(city)} added {S}{SL} without losing anyone important."))
    for k, nmk in ((star, S), (lost, L)):
        if k is not None and out and nmk in out[-1]:
            said["names"].add(k)
    if star is None:
        return out
    # what tips it (each sentence is built, then the one used marks who it named)
    after, fa = x.control(star)
    a_star = x.age(star) or 0
    tips = []  # (+1 helps the club, -1 hurts it, sentence)
    usage = ""  # (how his new club is using him, said whatever the grade)
    if lost is not None:
        after_l, fa_l = x.control(lost)
        a_lost = x.age(lost) or 0
        if after - after_l >= 1:
            more_ = f"{N._num(after - after_l)} more season{'s' if after - after_l != 1 else ''}"
            tips.append((1, x.turn("ctl+", seed + "c", f"{peek(star)} is under club control through {fa}, {more_} than {peek(lost)}.",
                                   f"They get {more_} of control: {peek(star)} through {fa}, {peek(lost)} through {fa_l}.",
                                   f"{peek(star)} is theirs through {fa}; {peek(lost)} would have been gone after {fa_l}.",
                                   f"The years matter here: {peek(star)} through {fa}, {peek(lost)} only through {fa_l}.",
                                   f"{peek(star)} comes with {more_} of club control than {peek(lost)} had.",
                                   f"Control tips it: {peek(star)} through {fa}, against {fa_l} for {peek(lost)}.")))
        elif after_l - after >= 1:
            gone_ = (fa_words(star, " after the season") + "." if after == 0 else f"only through {fa}.")
            tips.append((-1, x.turn("ctl-", seed + "c", f"{peek(lost)} was under club control through {fa_l}; {peek(star)} " + gone_,
                                    f"They gave up years: {peek(lost)} was theirs through {fa_l}, {peek(star)} "
                                    + ("is a rental." if after == 0 else f"is theirs through {fa}."),
                                    f"{peek(lost)} came with control through {fa_l}; {peek(star)} " + gone_,
                                    f"The years cut the other way: {peek(lost)} through {fa_l}, {peek(star)} "
                                    + ("for the rest of this season." if after == 0 else f"through {fa}."),
                                    f"They traded {peek(lost)}, theirs through {fa_l}, for {peek(star)}, "
                                    + ("a rental." if after == 0 else f"theirs only through {fa}."),
                                    f"In years of control, they gave more than they got: {fa_l} for {peek(lost)}, "
                                    + ("this season only" if after == 0 else str(fa)) + f" for {peek(star)}.")))
        if not racing and a_star and a_lost and a_lost - a_star >= 2:
            tips.append((1, f"They got younger: {peek(star)} is {a_star}, {peek(lost)} {a_lost}."))
        elif not racing and a_star and a_lost and a_star - a_lost >= 2:
            tips.append((-1, f"They got older, {a_star} for {a_lost}, which a club {x.standing(t)} doesn't need."
                         if x.standing(t) else f"They got older, {a_star} for {a_lost}, which a selling club doesn't "
                                               "need."))
    role = x.role(star)[0]
    if role == "SP" and x.staff_role(star, t) == "pen":  # (a starter the club has in long relief for now)
        usage = (pick(seed + "lr", f"For now he's in their bullpen, not the rotation, but he could move into it later "
                                              "in the season.",
                                 f"They're using him in relief for now; a spot in the rotation could open up as the "
                                 "season goes on.",
                                 f"He's working out of the bullpen for now, with the rotation a possibility down the "
                                 "line.",
                                 "He'll start out in relief, with a chance to join the rotation later.",
                                 "The bullpen first; the rotation may come.", "He's a long man for now, a possible starter later."))
    if racing:
        mates = [m for m in x.cn["roster_of"].get(x.org(t), []) if x.role(m)[0] == role]
        when = x.when_words(x.trade_day)
        if not usage and role and mates and max(mates, key=x.value) == star and (role != "SP" or
                                                                         x.staff_role(star, t) == "rotation"):
            tips.append((1, f"On paper, {peek(star)} is their best {role_word(star)} {when}."))
        if after == 0:
            tips.append((0, f"{peek(star)} {fa_words(star, ' after the season')}, so he's a rental."))
    elif x.contending(t) is False and after >= 3 and a_star and a_star <= 26:
        tips.append((1, f"At {a_star}, {peek(star)} fits a club {x.standing(t) or 'building for later'}."))
    if lost is not None and after_l == 0 and after >= 1:  # (they gave up a rental for a player they keep)
        tips.append((-1 if bad else 1, pick(seed + "rn", f"Still, {peek(lost)} {fa_words(lost, ' after the season')}, and "
                                                         f"{peek(star)} is theirs through {fa}.",
                                            f"{peek(lost)} could have walked after the season anyway; {peek(star)} is "
                                            f"under club control through {fa}.",
                                            f"{peek(lost)} was a short-timer; {peek(star)} is theirs through {fa}.",
                                            f"They lose {peek(lost)}, who could leave after the season, and gain {peek(star)} through {fa}.",
                                            f"{peek(lost)} {fa_words(lost, ' after the season')}; {peek(star)} won't be "
                                            f"going anywhere until after {fa}.",
                                            f"They swapped a short-timer, {peek(lost)}, for {peek(star)}, who's theirs through {fa}.")))
        if bad:  # (said ahead of the other things that went against them)
            tips.insert(0, tips.pop())
    ahead = outlook(x, star, seed) if not racing else ""
    want = 1 if good else -1 if bad else 0
    tip = next((z for z in tips if z[0] == want), None) or next((z for z in tips if z[0] == 0), None) or \
        (next(iter(tips), None) if want == 0 else None)
    if tip:
        out.append(tip[1])
        for k in (star, lost):
            if k is not None and x.name(k) in tip[1]:
                said["names"].add(k)
    out = out[:2]
    if usage:
        out.append(usage.replace("For now he's", f"For now {x.last(star)} is", 1).replace(
            "They're using him", f"They're using {x.last(star)}", 1).replace("He's working", f"{x.last(star)} is working", 1))
    if ahead and (x.control(star)[0] >= 2):
        just = bool(out) and x.last(star) in out[-1] and not (lost is not None and x.last(lost) in out[-1])
        # (named in the line before, and nobody else: "he", not "As for Kubel")
        out.append(f"{x.last(star)} " + ahead[3:] if ahead.startswith("He ") and not just else
                   (ahead if just or not out else f"{x.last(star)} is " + ahead[5:]) if ahead.startswith("He's ") else
                   (cap(ahead) if just else f"As for {x.last(star)}, " + ahead[0].lower() + ahead[1:]))
    return out


def trade_article(x, tr):
    snap = (x.save.get("snapshots") or {}).get(N.trade_key(tr))
    if snap:
        x.freeze(snap)
    try:
        art = _trade_article_dated(x, tr)
    finally:
        if snap:
            x.freeze(None)
    if art and snap and not snap.get("preseason"):
        since = since_trade(x, tr, snap)
        if since:
            d_ = N.day(x.today)
            art[6].append(("h", f"Since the deal (through {N.AP_MONTHS[d_.month - 1]} {d_.day})"))
            art[6].append(("p", " ".join(since)))
    return art


def since_trade(x, tr, snap):
    """How the players in a deal have done since it, from their lines then (the trade's snapshot) and now: once
    it's ten days old, each with 20 at-bats or five innings since. [sentences], the biggest names first"""
    if not x.today or x.today - tr["day"] < 10 or snap.get("year") != x.stats.get("year"):
        return []
    out = []
    keys = sorted({k for sd in tr["sides"] for k in sd["players"]}, key=x.value, reverse=True)
    turn = zlib.crc32(str(tr["day"]).encode()) % 3

    def pick(seed_, *o):  # (each player's line said a different way from the one before)
        return o[(turn + len(out)) % len(o)]
    for k in keys[:4]:
        now_b, now_p = x.stats["bat"].get(k), x.stats["pit"].get(k)
        then_b, then_p = snap["bat"].get(str(k)) or {}, snap["pit"].get(str(k)) or {}
        team = x.club_of(k)
        if team is None:
            continue
        seed = f"{tr['day']}{k}st"
        if x.is_pitcher(k) and now_p:
            d = collections.Counter(now_p)
            d.subtract(then_p)
            if d["outs"] < 15:
                continue
            era = 27 * d["er"] / d["outs"]
            rec = f"{d['w']}-{d['l']}, " if d["w"] or d["l"] else ""
            sv = f", {N._num(d['sv'])} save{'s' if d['sv'] != 1 else ''}" if d["sv"] else ""
            out.append(pick(seed, f"Since the trade, {x.name(k)} has {an(f'{era:.2f}')} {era:.2f} ERA in {ip(d['outs'])} "
                                  f"innings ({rec}{N._num(d['so'])} strikeouts{sv}) for the {x.club(team)}.",
                            f"{x.name(k)} has pitched to {an(f'{era:.2f}')} {era:.2f} ERA over {ip(d['outs'])} innings for "
                            f"the {x.club(team)}" + (f" ({rec.rstrip(', ')}{sv})" if rec or sv else "") + ".",
                            f"For the {x.club(team)}, {x.name(k)} has {'been sharp' if era < 3.5 else 'held his own' if era < 4.6 else 'struggled'}: "
                            f"{era:.2f} ERA in {ip(d['outs'])} innings.",
                            f"{x.name(k)}'s line with the {x.club(team)}: {an(f'{era:.2f}')} {era:.2f} ERA in {ip(d['outs'])} innings.",
                            f"In {ip(d['outs'])} innings for the {x.club(team)}, {x.name(k)} has {an(f'{era:.2f}')} {era:.2f} ERA.",
                            f"The {x.club(team)} have gotten {ip(d['outs'])} innings of {era:.2f} ERA ball from {x.name(k)}.").replace("(, ", "(").replace(" ()", ""))
        elif now_b:
            d = collections.Counter(now_b)
            d.subtract(then_b)
            if d["ab"] < 20:
                continue
            avg = N.rate3(d["h"] / d["ab"])
            extra = ", ".join(z for z in ((f"{d['hr']} HR" if d["hr"] else ""), (f"{d['rbi']} RBI" if d["rbi"] else "")) if z)
            out.append(pick(seed, f"Since the trade, {x.name(k)} is hitting {avg} ({d['h']}-for-{d['ab']})" +
                                  (f" with {extra.replace(', ', ' and ')}" if extra else "") + f" for the {x.club(team)}.",
                            f"{x.name(k)} has hit {avg} for the {x.club(team)} since the deal, {d['h']}-for-{d['ab']}" +
                            (f", {extra}" if extra else "") + ".",
                            f"With the {x.club(team)}, {x.name(k)} is {d['h']}-for-{d['ab']} ({avg})" +
                            (f", {extra}" if extra else "") + ".",
                            f"{x.name(k)} is batting {avg} with the {x.club(team)}" + (f", with {extra}" if extra else "") + ".",
                            f"For the {x.club(team)}: {x.name(k)}, {d['h']}-for-{d['ab']}" + (f", {extra}" if extra else "") + ".",
                            f"{x.name(k)}'s line since the trade: {avg}, {d['h']}-for-{d['ab']}" + (f", {extra}" if extra else "") + "."))
    return out


def _trade_article_dated(x, tr):
    """the trade's story, told as of the day it was made (its standings, its part of the season)"""
    before = x.as_of(tr["day"])
    x.trade_day = tr["day"]
    x.graded = {"names": set(), "lines": set()}
    try:
        return _trade_article(x, tr)
    finally:
        x.at = before
        x.trade_day = None


def _trade_article(x, tr):
    db = x.db
    a, b = tr["sides"]
    if not a["players"] and not b["players"]:
        return None
    big = x.org(a["team"]) in x.rec or x.org(b["team"]) in x.rec
    sa, sb = x.trade_net(tr, 0), x.trade_net(tr, 1)
    # told from the side that got the biggest name
    va = sum(x.value(k) for k in b["players"])
    vb = sum(x.value(k) for k in a["players"])
    buyer, seller = (sa, sb) if va >= vb else (sb, sa)
    star = max(buyer["got"], key=x.value, default=None)
    seed = f"{tr['day']}{star}"
    B, S = buyer["team"], seller["team"]
    if x.at == {} and x.phase(tr["day"]) == "spring":  # (before the season: who won last season expects to contend)
        x.guess = {x.org(t): (lambda r: r[0] > r[1])(x.last_record(t)) for t in (B, S)}
        sa, sb = x.trade_net(tr, 0), x.trade_net(tr, 1)
        buyer, seller = (sa, sb) if buyer["team"] == sa["team"] else (sb, sa)
    elif x.at == {}:  # (standings unknown: the club that got the big-leaguer is the one buying)
        x.guess = {x.org(B): star is not None and x.in_majors(star), x.org(S): False}
        sa, sb = x.trade_net(tr, 0), x.trade_net(tr, 1)
        buyer, seller = (sa, sb) if buyer["team"] == sa["team"] else (sb, sa)
    d = N.day(tr["day"])
    when = d.strftime("%A")
    got_names = listed([f"{x.describe(k)} {x.name(k)}" for k in buyer["got"]])
    gave_names = listed([f"{x.describe(k)} {x.name(k)}" for k in buyer["gave"]])
    if star is None:
        head = f"{x.club(B)} and {x.club(S)} make a deal"
    else:
        head = pick(seed, f"{x.club(B)} acquire {x.name(star)} from {x.city(S)}",
                    f"{x.club(S)} trade {x.name(star)} to {x.city(B)}",
                    f"{x.name(star)} dealt to {x.city(B)}", f"{x.city(B)} lands {x.name(star)}", f"{x.club(B)} trade for {x.name(star)}",
                    f"{x.name(star)} headed to {x.city(B)}")
    gave_ = listed([x.name(k) for k in buyer["gave"]])
    dek = pick(seed + "dk", f"The {x.club(S)} get {gave_} in return.", f"Going the other way: {gave_}.",
               f"In exchange, the {x.club(S)} add {gave_}.",
               f"{gave_} {'head' if len(buyer['gave']) > 1 else 'heads'} to {x.city(S)} in the deal.",
               f"The {x.club(S)} receive {gave_}.") if star and buyer["gave"] else ""
    blocks = []
    lede = pick(seed, f"The {x.full(B)} acquired {got_names or 'a player'} from the {x.full(S)} on {when}, sending "
                      f"{gave_names or 'nothing of note'} the other way.",
                f"The {x.full(S)} traded {got_names or 'a player'} to the {x.full(B)} on {when} for "
                f"{gave_names or 'future considerations'}.",
                f"In a deal completed {when}, the {x.full(B)} landed {got_names or 'a player'} from the {x.full(S)} "
                f"for {gave_names or 'future considerations'}.",
                f"The {x.full(B)} picked up {got_names or 'a player'} from the {x.full(S)} on {when}, giving up "
                f"{gave_names or 'nothing of note'}.",
                f"{when}'s trade sent {got_names or 'a player'} from the {x.full(S)} to the {x.full(B)} for "
                f"{gave_names or 'future considerations'}.",
                f"The {x.full(B)} made a trade {when}, getting {got_names or 'a player'} from the {x.full(S)} for "
                f"{gave_names or 'future considerations'}.")
    blocks.append(("p", lede))
    stood = False  # (the standings said already: "The fit" doesn't repeat them)
    if big and not x.looking_back:  # where the two clubs stand (as of the deal)
        lead = pick(seed + "s", "At the time of the deal, ", "Where they stand: ", "", "In the standings, ", "", "On the day of the deal, ")
        verb = "were" if lead.startswith(("At the time", "On the day")) else "are"
        bits = [f"{x.standing_rec(t)} {verb} {x.standing(t)}" for t in (B, S) if x.org(t) in x.rec and x.standing(t)]
        if len(bits) == 2 and x.standing(B) == x.standing(S) and "wild card" in x.standing(B):  # (the same words twice)
            bits = [f"{x.standing_rec(B)} and {x.standing_rec(S)[4:] if x.standing_rec(S).startswith('the ') else x.standing_rec(S)} "
                    f"{verb} both {x.standing(B).replace('the wild card race', 'their wild card races')}"]
        if bits:
            blocks.append(("p", cap(lead + "; ".join(bits) + ".")))
            stood = any(x.standing_rec(B) in b_ for b_ in bits)
    for side in (buyer, seller):
        if not side["got"]:
            continue
        blocks.append(("h", f"What the {x.club(side['team'])} get"))
        for k in sorted(side["got"], key=x.value, reverse=True):
            blocks.append(("p", player_paragraph(x, k, side["team"], seed + str(k))))
    minors = not any(x.in_majors(k) for k in buyer["got"] + seller["got"])
    if minors and big:  # (a deal of minor leaguers: nobody in it changes a big-league race)
        blocks.append(("h", "The fit"))
        blocks.append(("p", x.turn("farmfit", seed + "m", "A deal of minor leaguers: none of them is in the big leagues this season.",
                                 "Neither big-league club is any different today.",
                                 "It's a minor-league deal; the big-league clubs stay as they were.",
                                 "This is a deal for the player development people, not the pennant race.",
                                 "Nobody in this one is on a big-league roster; it's a swap of farm depth.",
                                 "This one won't touch either big-league club this season; it's about the farm.",
                                 f"A trade between the {x.club(buyer['team'])}' and {x.club(seller['team'])}' "
                                 "farm systems; neither big-league roster changes.",
                                 "Both sides deal from their minor-league depth here.",
                                 "No big-leaguers involved: it's organizational depth for organizational depth.")))
    elif big and x.org(B) in x.rec and star is not None:
        group = lambda r: {"LSP": "SP", "LRP": "RP", "CL": "RP"}.get(r, r)
        filled = {group(x.role(k)[0]) for k in buyer["got"] if x.role(k)[0]}
        need = [r for r in x.needs(B) if group(r) not in filled]  # (not the spot the trade just went to)
        fit = []
        if x.looking_back:
            made = lambda t: "made the postseason" if x.contending(t) else "missed the postseason"
            fit.append(f"The {x.club(B)} {made(B)}" + (
                "." if x.org(S) not in x.rec else f", and so did the {x.club(S)}." if x.contending(B) == x.contending(S)
                else f"; the {x.club(S)} {made(S)}."))
        elif x.contending(B):
            area = HELP.get(x.role(star)[0], "help")
            if x.role(star)[2]:
                area = "a closer"
            sit = f"At {x.record(B)}, {x.standing(B)}, the" if x.standing(B) and not stood else "The"
            ph, when = x.phase(tr["day"]), x.when_words(tr["day"])
            a_ = "an" if x.describe(star)[0] in "aeiou" else "a"
            if ph == "spring":
                w_, l_ = x.last_record(B)
                opener = (f"Coming off {an(w_)} {w_}-{l_} season, the {x.club(B)} expect to contend and wanted {area}"
                          if w_ + l_ else f"The {x.club(B)} expect to contend this season and wanted {area}")
                fit.append(pick(seed + "f", f"{opener}; {x.last(star)} gives them {a_} {x.describe(star)} {when}.",
                                f"The {x.club(B)} went into the season looking for {area}, and {x.last(star)} fits the bill.",
                                f"The {x.club(B)} are building to win this season, and {area} was the priority.",
                                f"{cap(area)} was the need, and the {x.club(B)} met it with {x.last(star)}.",
                                f"The {x.club(B)} needed {area}. Now they have {x.last(star)}."))
            else:
                fit.append(pick(seed + "f", f"{sit} {x.club(B)} are contending and wanted {area} now; {x.last(star)} "
                                            f"gives them {a_} {x.describe(star)} {when}.",
                                f"{sit} {x.club(B)} went looking for {area} {when}, and {x.last(star)} fits the bill.",
                                f"{sit} {x.club(B)} are playing for this season, and {area} was the priority.",
                                f"{sit} {x.club(B)} are in it, and they needed {area}; enter {x.last(star)}.",
                                f"{sit} {x.club(B)} needed {area}, and {x.last(star)} gives it to them." if not x.role(star)[2]
                                else f"{sit} {x.club(B)} needed {area} and got one in {x.last(star)}."))
        elif x.control(star)[0] == 0:  # (a rental to a club out of the race, or one whose place isn't known)
            st_ = f" ({x.record(B)}, {x.standing(B)})" if x.standing(B) and not stood else ""
            fit.append(pick(seed + "f", f"{x.last(star)} can become a free agent after the season, so this is a move for "
                                        f"now; the {x.club(B)}{st_} would need a strong finish for it to pay off.",
                            f"It's a short-term move for the {x.club(B)}{st_}: {x.last(star)} is signed only through "
                            "this season, unless they keep him.",
                            f"The {x.club(B)}{st_} get {x.last(star)} for the rest of the season; after that, he can "
                            "become a free agent.",
                            f"{x.last(star)} is a rental for the {x.club(B)}{st_}: free agency follows the season.",
                            f"The {x.club(B)}{st_} are renting {x.last(star)}; he can leave when the season ends.",
                            f"It's a win-now rental for the {x.club(B)}{st_}.") if x.standing(B) else
                       pick(seed + "f", f"For the {x.club(B)}, it's a move for this season; {x.last(star)} can become a "
                                        "free agent when it's over.",
                            f"{x.last(star)} is signed only through this season, so the {x.club(B)} are buying "
                            "for now.",
                            f"A rental: {x.last(star)} can leave as a free agent after the season.",
                            f"The {x.club(B)} get {x.last(star)} for the rest of the year; free agency comes after.",
                            f"This is about now for the {x.club(B)}; {x.last(star)} can walk after the season."))
        elif x.standing(B):
            fit.append(pick(seed + "f", (f"At {x.record(B)}, {x.standing(B)}, the {x.club(B)} are out of it, so this "
                                         "one looks ahead to next season.") if not stood else
                            f"The {x.club(B)} are out of it, so this one looks ahead to next season.",
                            f"The {x.club(B)} ({x.record(B)}) are {x.standing(B)} and building for next year.",
                            f"This one is about next season for the {x.club(B)}, {x.record(B)} and {x.standing(B)}.",
                            f"With the {x.club(B)} at {x.record(B)}, this is a move for later.",
                            f"Next year is the target for the {x.club(B)} ({x.record(B)})."))
        else:
            fit.append(x.turn("ahead", seed + "ah", f"For the {x.club(B)}, this one looks ahead more than it helps now.",
                              f"The {x.club(B)} are thinking about later more than now.",
                              f"It's a move for the future in {x.city(B)}.",
                              f"Don't expect it to change much for the {x.club(B)} this season.",
                              f"The payoff for the {x.club(B)}, if there is one, comes later.",
                              f"It's more about next year than this one for the {x.club(B)}."))
        if need:
            two = [NEED_WORDS.get(r, r) for r in apart(need)[:2]]
            fit.append(f"Heading into the winter, their biggest {'need is' if len(two) == 1 else 'needs are'} "
                       f"{listed(two)}." if x.looking_back else
                       pick(seed + "n", f"Their weakest spot now is {two[0]}.",
                            f"What they could still use: {listed(two)}.",
                            f"{cap(listed(two))} {'is' if len(two) == 1 else 'are'} still the "
                            f"{'need' if len(two) == 1 else 'needs'}.",
                            f"Still on the list: {listed(two)}.", f"They still need {listed(two)}.",
                            f"The holes that remain: {listed(two)}."))
        if not x.looking_back and x.org(S) in x.rec and not x.contending(S):
            out_of = (f"The {x.club(S)} ({x.record(S)}, {x.standing(S)}) don't expect to be in the playoff race"
                      if x.standing(S) and not stood else
                      f"The {x.club(S)} don't expect to be in the playoff race" if x.standing(S) else
                      f"The {x.club(S)} dealt from their roster before a game was played, a sign they don't expect to "
                      "contend" if x.phase(tr["day"]) == "spring" else
                      f"The {x.club(S)} sold, a sign they don't see themselves in the race")
            fit.append(out_of + pick(seed + "q", ", so they're rebuilding for the future.",
                                     ", so they're preparing for next season and beyond.",
                                     ", and they're building toward next year.", ", so next year is the focus.", ", and they're thinking about the future.",
                                     ", so this is about the years ahead."))
        money = money_note(x, tr, buyer, seller, seed)
        if money:
            fit.append(money)
        blocks.append(("h", "The fit"))
        blocks.append(("p", " ".join(fit)))
    if big:
        blocks.append(("h", "Grades"))
        items, said = [], None
        # (minor leaguers for minor leaguers: ratings tell a little, not an A or a D; the grades stay in B+ .. C+)
        soft = {"A": "B+", "A-": "B+", "C": "C+", "C-": "C+", "D": "C+"}
        for side, other in ((buyer, seller), (seller, buyer)):
            if minors:
                side = dict(side, grade=soft.get(side["grade"], side["grade"]))
            if x.org(side["team"]) in x.rec or side["got"]:
                said = grade_blurb(x, side, other, seed + str(side["team"]), minors, avoid=said)
                why = grade_reasons(x, side, minors, seed + str(side["team"]))
                items.append((f"{x.club(side['team'])}: {side['grade']}", " ".join([said] + why)))
        blocks.append(("ol", items))
    teams = [B, S]
    return ("Trade", head, dek, tr["day"], teams, buyer["got"] + seller["got"], blocks)


# ---- a signing or a call-up ------------------------------------------------------------------------------------------
def move_article(x, mv, s):
    k, to = mv["player"], mv["team"]
    sub = s.get("sub")
    imp = x.db.importance(k)
    org = x.org(to)
    seed = f"{mv['day']}{k}"
    age = x.age(k)
    if sub == "Signed" and (imp >= 0.3 or to in x.rec):
        farm_ = (f" and assigned him to {x.db.farm(to)}." if to != org else ".")
        blocks = [("p", pick(seed, f"The {x.full(org)} signed {x.describe(k)} {x.name(k)}" + farm_,
                             f"{x.name(k)} has signed with the {x.full(org)}" +
                             (f", who sent him to {x.db.farm(to)}." if to != org else "."),
                             f"The {x.full(org)} added {x.describe(k)} {x.name(k)}" + farm_,
                             f"{cap(x.describe(k))} {x.name(k)} is joining the {x.full(org)}" +
                             (f", starting out at {x.db.farm(to)}." if to != org else "."),
                             f"The {x.full(org)} have a new {x.describe(k)}: {x.name(k)}" +
                             (f", headed to {x.db.farm(to)}." if to != org else "."),
                             f"{x.name(k)} is the {x.full(org)}' newest {x.describe(k)}" +
                             (f", assigned to {x.db.farm(to)}." if to != org else "."),
                             f"The {x.full(org)} brought in {x.describe(k)} {x.name(k)}" + farm_))]
        line = x.line(k, suffix=False)
        bio = (pick(seed + "bi", f"He's {age}" + (f" and {verb_line(x, k, line, present=True)}" if line else "") + ".",
                    (f"The {age}-year-old {verb_line(x, k, line, present=True)}." if line else f"He's {age}."),
                    (f"He {verb_line(x, k, line, present=True)}. He's {age}." if line else f"He's {age}."),
                    (f"At {age}, he {verb_line(x, k, line, present=True)}." if line else f"He's {age}."),
                    (f"He's {age}, and he {verb_line(x, k, line, present=True)}." if line else f"He's {age}."),
                    (f"The {x.describe(k)} is {age} and {verb_line(x, k, line, present=True)}." if line else f"He's {age}."))
               if age else f"He {verb_line(x, k, line, present=True)}." if line else "")
        if bio:
            sk = skills_note(x, k, seed + "sk")
            blocks.append(("p", bio.replace("He is ", "He's ").replace("he is ", "he's ") + (" " + sk if sk else "")))
        lv = x.leaving_line(k, org, seed, before=N.day(mv["day"]).year + (0 if N.day(mv["day"]).month < 4 else 1))
        if lv:  # (a long run with one club, over)
            blocks.insert(1, ("p", lv))
        pay, years = x.pay(k)
        got_ = next((d for d in reversed(N.deals_of(x.save.get("ledger"), k)) if d["day"] >= mv["day"] - 7 and
                     d["kind"] == "signed" and d["pay"] == pay), None)
        if got_:  # (the deal as he signed it, not what's left of it a season on)
            years = got_["years"]
        if pay and years == 1:  # (one year: no "a season")
            blocks.append(("p", pick(seed + "py", f"The deal pays him {N.money(pay)} for one year.", f"It's a one-year deal at {N.money(pay)}.",
                                     f"He'll make {N.money(pay)} this season.", f"Terms: one year, {N.money(pay)}.",
                                     f"The contract: one year at {N.money(pay)}.", f"He signed for one year at {N.money(pay)}.")))
        elif pay:
            yw = (f"{N._num(years)} year{'s' if years != 1 else ''}") if years else ""
            blocks.append(("p", pick(seed + "py", f"The deal pays him {N.money(pay)} a season" + (f" for {yw}." if yw else "."),
                                     (f"It's {an(N._num(years))} {N._num(years)}-year deal at {N.money(pay)} a season." if years and years > 1 else
                                      f"It's a one-year deal at {N.money(pay)}." if years == 1 else
                                      f"He'll make {N.money(pay)} a season."),
                                     f"He'll make {N.money(pay)} a season" + (f" for {yw}." if yw else "."),
                                     f"Terms: {N.money(pay)} a season" + (f", {yw}." if yw else "."),
                                     f"The contract: {N.money(pay)} a season" + (f" for {yw}." if yw else "."),
                                     (f"He signed for {yw} at {N.money(pay)} a season." if yw else f"He signed for {N.money(pay)} a season."))))
        need = x.needs(org)
        if need:
            blocks.append(("p", f"{cap(x.poss(org))} biggest needs: {listed([NEED_WORDS.get(r, r) for r in apart(need)[:2]])}."))
        pay_, yrs_ = pay, years
        dek_ = pick(seed + "dk", (f"{N._num(yrs_).capitalize()} years, {N.money(pay_)} a season." if yrs_ != 1 else f"One year, {N.money(pay_)}."
                                  if pay_ and yrs_ else f"A new {x.describe(k)} for the {x.club(org)}."),
                    f"A new {x.describe(k)} for the {x.club(org)}.",
                    f"The {x.club(org)} add {'depth' if to != org else an(x.describe(k)) + ' ' + x.describe(k)}.",
                    f"A signing for the {x.club(org)}.", f"New in the {x.club(org)} organization.",
                    f"The {x.club(org)} bring him in.")
        return ("Signing", s["head"], dek_, mv["day"], [org], [k], blocks)
    if sub == "Call-up" and to in x.rec and (x.service(k) <= 1 and imp >= 0.3 or x.db.players.get(k, {}).get(43) == "1"):
        farm = [r for r in x.save["history"].get(k, []) if r["year"] == x.year and r["team"] >= len(x.db.franchises)]
        agg = collections.Counter()
        for r in farm:
            if r["batter"] != x.is_pitcher(k):
                agg.update(r["stats"])
        blocks = [("p", pick(seed, f"The {x.full(org)} called up {x.describe(k)} {x.name(k)}" +
                             (f", {age}," if age else "") + " from the farm.",
                             f"{x.name(k)} is in the big leagues: the {x.full(org)} called "
                             f"{'him' if not age else f'the {age}-year-old'} up.",
                             f"The {x.full(org)} promoted {x.describe(k)} {x.name(k)}" +
                             (f", {age}," if age else "") + " to the big club.",
                             f"{x.name(k)} got the call: the {x.full(org)} brought up the "
                             f"{f'{age}-year-old ' if age else ''}{x.describe(k)}.",
                             f"It's {x.name(k)}'s turn: the {x.full(org)} have called him up.",
                             f"The {x.full(org)} added {x.name(k)} from the minors.",
                             f"Up from the minors: {x.describe(k)} {x.name(k)} joins the {x.full(org)}."))]
        if agg:
            if x.is_pitcher(k) and agg.get("outs"):
                era = 27 * agg["er"] / agg["outs"]
                blocks.append(("p", f"He had {an(f'{era:.2f}')} {era:.2f} ERA in {agg['outs'] // 3} innings in the minors this season"
                               + (f", with {agg['so']} strikeouts." if agg.get("so") else ".")))
            elif agg.get("ab"):
                blocks.append(("p", f"He was hitting {N.rate3(agg['h'] / agg['ab'])} with {agg['hr']} home runs and "
                               f"{agg['rbi']} RBI in the minors this season."))
        school = (x.save.get("colleges") or {}).get(k)  # (drafted out of a draft class from MVP 06)
        if school and x.name(k) == f"{school[0]} {school[1]}".strip():
            blocks.append(("p", pick(seed + "col", f"He was drafted out of {school[2]} after the {school[4]} season.",
                                     f"He played his college ball at {school[2]} and was drafted after the {school[4]} season.")))
        sk = skills_note(x, k, seed + "sk")
        if sk:
            blocks.append(("p", pick(seed + "sr", "The scouting report: ", "What the scouts say: ", "", "",
                                     "What he brings: ") + sk))
        role, hand, closer = x.role(k)
        need = x.needs(org)
        key = "LSP" if role == "SP" and hand == "L" else role
        if role and (role in need or key in need):
            blocks.append(("p", f"He fills a need: {NEED_WORDS.get(role, role)} has been {x.poss(org)} weakest spot."))
        first = first_games(x, k, mv["day"], seed)
        if first:
            blocks.append(("p", first))
        if x.contending(org):
            blocks.append(("p", f"The {x.club(org)}{x.paren(org)} are {x.standing(org)}."))
        dek_ = pick(seed + "dk", "From the farm to the big leagues.", f"A first look for the {x.club(org)}.",
                    "His turn in the big leagues.", f"The {x.club(org)} call on a prospect.", "Up from the minors.", f"A new face for the {x.club(org)}.")
        return ("Call-up", s["head"], dek_, mv["day"], [org], [k], blocks)
    return None


def first_games(x, k, since, seed):
    """A called-up player's first big-league games since the call, from the box scores: his first game, and his
    line since once there are a few. "" without a box with him in it"""
    pit = x.is_pitcher(k)
    games = []
    for key_, bx in (x.c.get("box") or {}).items():
        if key_[0] < since or (x.today and key_[0] > x.today):
            continue
        for t, rows in bx["pit" if pit else "bat"].items():
            r = next((r for r in rows if r[0] == k), None)
            if r is not None:
                games.append((key_[0], key_[3] if len(key_) > 3 else 1, key_[1] if key_[2] == t else key_[2], r))
    if not games:
        return ""
    games.sort(key=lambda z: z[:2])
    d, _, opp, r = games[0]
    dt = N.day(d)
    when = f"{N.AP_MONTHS[dt.month - 1]} {dt.day}"
    nm = x.name(k)
    w = pit_words(x, r, seed, opp) if pit else bat_words(x, r, seed)
    w = w[len(nm) + 1:] if w.startswith(nm + " ") else ""
    if not w and not pit:
        w = f"went 0-for-{r[1]}" if r[1] else "came off the bench" if not r[1] else ""
    if not w:
        w = f"pitched {ip(r[1])} inning{'s' if r[1] != 3 else ''}" if r[1] else ""
    if not w:
        return ""
    vs = "" if x.club(opp) in w else f" against the {x.club(opp)}"
    big = len(x.db.franchises)
    debut = not any(r_["team"] < big and r_["stats"] for r_ in x.save["history"].get(k, []) if r_["year"] < x.year) \
        and games[0][0] - since <= 10
    out = pick(seed + "fg", f"In his big-league debut, {when}{vs}, he {w}.", f"His debut came {when}{vs}: he {w}.",
               f"In his first big-league game, {when}{vs}, he {w}.", f"He made his debut {when}{vs} and {w}.",
               f"First game in the big leagues, {when}{vs}: he {w}.", f"The debut, {when}{vs}: he {w}.") if debut else \
        pick(seed + "fg", f"In his first game since the call-up, {when}{vs}, he {w}.",
             f"In his first game back up, {when}{vs}, he {w}.", f"Back in the big leagues {when}{vs}, he {w}.",
             f"His first game up, {when}{vs}: he {w}.", f"He returned {when}{vs} and {w}.", f"First game back, {when}{vs}: he {w}.")
    if len(games) >= 4:
        if pit:
            outs = sum(z[3][1] for z in games)
            er = sum(z[3][4] for z in games)
            if outs >= 9:
                era = 27 * er / outs
                out += f" In {N._num(len(games))} games since the call, he has {an(f'{era:.2f}')} {era:.2f} ERA over {ip(outs)} innings."
        else:
            ab = sum(z[3][1] for z in games)
            h = sum(z[3][3] for z in games)
            hr = sum(z[3][5] for z in games)
            if ab >= 10:
                out += pick(seed + "fs", f" Since the call, he's {h}-for-{ab} ({N.rate3(h / ab)})",
                            f" Over {N._num(len(games))} games he's hitting {N.rate3(h / ab)} ({h}-for-{ab})",
                            f" He's {h}-for-{ab} ({N.rate3(h / ab)}) since coming up", f" So far: {h}-for-{ab}, {N.rate3(h / ab)}",
                            f" In {N._num(len(games))} games up, he's {h}-for-{ab}", f" His line since the call: {h}-for-{ab} ({N.rate3(h / ab)})") + \
                       (f" with {N._num(hr)} home run{'s' if hr != 1 else ''}." if hr else ".")
    return out


# ---- the trade deadline -----------------------------------------------------------------------------------------
def deadline_articles(x, c):
    """(as of the deadline: its standings; see _deadline_articles; none with the dynasty's Trade Deadline off)"""
    if not x.today or not x.save.get("trade_deadline", True):
        return []
    now = N.day(x.today)
    deadline = datetime.date(now.year, *N.DEADLINE)
    before = x.as_of((deadline - N.DAY0).days + 1)
    try:
        return _deadline_articles(x, c)
    finally:
        x.at = before


def deadline_day_articles(x, c):
    """On deadline day (and the day before): the last-minute picture. The week's deals, the contenders still
    shopping and what they need (with a player on the market who'd fit), the best players still on the block, and
    where your club stands. [(article, head, body, score)]"""
    dw = c.get("deadline")
    if not dw or x.post or dw["days"] not in (0, 1) or not x.today:
        return []
    user = c.get("user")
    today = x.today
    sd = f"{today}ddy"
    P = lambda tag, *o: pick(sd + tag, *o)
    nm = lambda k: x.name(k)

    def tag(k):  # ("RF", "3B/IF": his position, and his secondary one when it's how he fits)
        sl = N.second_label(x.db, k)
        p_ = N.FIELD.get(N.listed_code(x.db, k)) or x.db.pos(k) or ""
        return p_ + (f"/{sl}" if sl and sl != p_ else "")
    week = [s_ for s_ in dw["deals"] if today - s_["day"] <= 7]
    total = len(dw["deals"])
    when = "Today is" if dw["days"] == 0 else "Tomorrow is"
    intro = P("i", f"{when} the trade deadline. {cap(N._num(total))} deal"
                   f"{'s' if total != 1 else ''} involving big-league clubs {'have' if total != 1 else 'has'} been made since mid-June"
                   + (f", {N._num(len(week))} of them in the last week." if week else "."),
              f"{when} deadline day, the last chance to deal before the stretch run. Here's where things stand.",
              f"The clock is running out. {when} the trade deadline, and the contenders still have holes to fill.",
              f"{when} the deadline. Some clubs have made their moves; others are still on the phone.",
              f"{when} the trade deadline: the last window to deal until the winter.",
              f"{when} the trade deadline, and the phones are busy.")
    blocks = [("p", intro)]
    if week:
        blocks.append(("h", P("w", "The week's deals", "Done deals", "What's happened this week", "Deals so far", "The trades", "This week's trades")))
        blocks.append(("ul", [f"{s_['head']} ({N.AP_MONTHS[N.day(s_['day']).month - 1]} {N.day(s_['day']).day})"
                              for s_ in week[:6]]))
    market = [b for b in dw["block"] + dw.get("could", []) if b["team"] in x.rec]
    shop = []
    used = set()
    group = lambda q: {"LSP": "SP", "CL": "RP", "LRP": "RP"}.get(q, q)

    def fits_need(b, needs_):  # (his role, or a spot his secondary position covers, is one of the needs named)
        roles = {group(b.get("role") or "")} | {N.FIELD[q] for q in N.second_spots(x.db, b["player"]) if q in N.FIELD}
        return bool(roles & {group(q) for q in needs_})
    for r in dw["buyers"][:7]:
        t = r["team"]
        if not r["needs"] or t == user:  # (your club has its own part below)
            continue
        need = listed([N.ROLE_NAMES.get(q, q) for q in r["needs"][:2]])
        cand = next((b for b in market if t in (b.get("fits") or []) and b["team"] != t and b["player"] not in used
                     and fits_need(b, r["needs"][:2])), None)
        rec = f"{r['w']}-{r['l']}"
        st_ = x.standing(t)
        line = P(f"b{t}", f"The {x.club(t)} ({rec}" + (f", {st_}" if st_ else "") + f") want {need}.",
                 f"The {x.club(t)} ({rec}) could still use {need}.",
                 f"For the {x.club(t)} ({rec}), it's {need}.", f"{need[0].upper() + need[1:]} {'are the needs' if ' and ' in need else 'is the need'} for the {x.club(t)} ({rec}).",
                 f"The {x.club(t)} ({rec}) are shopping for {need}.", f"At {rec}, the {x.club(t)} are after {need}.")
        if cand:
            used.add(cand["player"])
            ck, ct = cand["player"], tag(cand["player"])
            line += " " + P(f"c{t}", f"{nm(ck)} ({ct}) of the {x.club(cand['team'])} would fit.",
                            f"One name to watch: {nm(ck)} ({ct}, {x.club(cand['team'])}).",
                            f"The {x.club(cand['team'])}' {nm(ck)} ({ct}) is the kind of player they're after."
                            if x.club(cand['team']).endswith(("s", "Sox")) else
                            f"{nm(ck)} ({ct}) of the {x.club(cand['team'])} is the kind of player they're after.",
                            f"Keep an eye on {nm(ck)} ({ct}) of the {x.club(cand['team'])}.",
                            f"{nm(ck)} ({ct}, {x.club(cand['team'])}) would be a match.",
                            f"A possible target: {nm(ck)} of the {x.club(cand['team'])} ({ct}).")
        shop.append(line)
    if shop:
        blocks.append(("h", P("s", "Still shopping", "The buyers", "Who's still looking", "Looking to add", "The contenders' wish lists", "Buyers")))
        blocks.append(("ul", shop))
    top = sorted(dw["block"], key=lambda b: -x.value(b["player"]))[:5]
    if top:
        blocks.append(("h", P("k", "Still on the block", "The best players available", "Who could still move", "Available", "The sellers' best", "On the market")))
        items = []
        for b in top:
            k = b["player"]
            fits = [f for f in (b.get("fits") or []) if f != b["team"]][:3]
            ln = x.short_line(k)
            items.append(f"{nm(k)}, {x.describe(k)}, {x.club(b['team'])}" + (f" ({ln})" if ln else "") +
                         (": " + P(f"f{k}", f"the {listed([x.club(f) for f in fits])} could use him.",
                                   f"interest from the {listed([x.club(f) for f in fits])}.",
                                   f"a fit for the {listed([x.club(f) for f in fits])}.", f"the {listed([x.club(f) for f in fits])} have shown interest.",
                                   f"watch the {listed([x.club(f) for f in fits])}.", f"he'd fit the {listed([x.club(f) for f in fits])}.") if fits else "."))
        blocks.append(("ul", items))
    if user is not None and user in x.rec:
        mine = next((r for r in dw["buyers"] if r["team"] == user), None)
        sell = next((r for r in dw["sellers"] if r["team"] == user), None)
        if mine:
            need = listed([N.ROLE_NAMES.get(q, q) for q in mine["needs"][:2]])
            fits = [b for b in market if user in (b.get("fits") or []) and b["team"] != user
                    and fits_need(b, mine["needs"][:2])][:3]
            txt = P("u", f"The {x.club(user)} are buyers" + ((f", and the hole is {need}." if len(mine["needs"][:2]) == 1 else f", and the holes are {need}.") if need else "."),
                    f"At {mine['w']}-{mine['l']}, the {x.club(user)} are in it" + (f"; {need} would help." if need else "."),
                    f"The {x.club(user)} ({mine['w']}-{mine['l']}) are buying" + (f", with {need} at the top of the list." if need else "."),
                    f"In the race at {mine['w']}-{mine['l']}, the {x.club(user)} could add" + (f" {need}." if need else " depth."),
                    f"The {x.club(user)} are in the hunt" + (f" and need {need}." if need else "."),
                    f"Contenders at {mine['w']}-{mine['l']}, the {x.club(user)} are looking" + (f" for {need}." if need else "."))
            if fits:
                txt += " " + P("v", "Names that fit: ", "On the market: ", "Worth a call: ", "Possible targets: ", "Players who'd fit: ", "Names to watch: ") + listed(
                    [f"{nm(b['player'])} ({tag(b['player'])}, {x.club(b['team'])})" for b in fits]) + "."
            blocks.append(("h", "Your club"))
            blocks.append(("p", txt))
        elif sell:
            blocks.append(("h", "Your club"))
            blocks.append(("p", P("u", f"The {x.club(user)} are out of the race; expect calls about their veterans.",
                                  f"At {sell['w']}-{sell['l']}, the {x.club(user)} are sellers. "
                                  "Contenders will come calling.",
                                  f"The {x.club(user)} ({sell['w']}-{sell['l']}) have veterans other clubs will want.",
                                  f"Out of it at {sell['w']}-{sell['l']}, the {x.club(user)} could sell.",
                                  f"The phones should be ringing for the {x.club(user)}, {sell['w']}-{sell['l']} and out of the race.",
                                  f"Selling season for the {x.club(user)} ({sell['w']}-{sell['l']}).")))
    if len(blocks) < 3:
        return []
    lead = (dw["buyers"][0]["team"] if dw["buyers"] else None)
    head = P("h", "Deadline day: who's buying, who's selling", "Trade deadline: the last-minute shopping list",
             "Down to the wire at the trade deadline", "Deadline day: the holes still to fill",
             f"Deadline day: what the {x.club(user)} need" if user in x.rec and any(r["team"] == user for r in dw["buyers"])
             else "Deadline day: the market's last hours", "The deadline is here: who needs what",
             "Last chance to deal: the deadline's final hours")
    body = P("y", "Who's still looking, who's still available and the week's deals.",
             "The contenders' last needs and the best players still on the block.",
             "The buyers, the sellers and the deals so far.", "Every contender's needs and who could fill them.",
             "Where the market stands as the deadline arrives.", "The last-minute shopping list, club by club.")
    teams = [r["team"] for r in dw["buyers"][:3]]
    return [(("Trade deadline", head, "The buyers, the sellers and the players still available.", today, teams, [],
              blocks), head, body, N.WEIGHTS["trade"] * 3.0)]


def _deadline_articles(x, c):
    """After the deadline (the rest of the season and the postseason): winners, losers and the clubs that stood pat;
    every deal ranked; the superlatives; each busy club's deals ranked; who gets a bigger role. [(article, head,
    body, score)]"""
    used_dl = {}  # (the ways of saying each thing this wrap-up has used: the next club's says it another way)

    def pick_new_dl(sd, *o):  # (by its place in the list, the list known by its first option's words)
        group = re.sub(r"[A-Z][\w.'-]*|\d+", "", str(o[0]))[:40] + str(len(o))
        taken = used_dl.setdefault(group, set())
        n_ = zlib.crc32(str(sd).encode()) % len(o)
        i_ = next(((n_ + j) % len(o) for j in range(len(o)) if (n_ + j) % len(o) not in taken), n_)
        taken.add(i_)
        if len(taken) >= len(o):  # (all used: start over)
            taken.clear()
        return o[i_]
    if not x.today:
        return []
    now = N.day(x.today)
    deadline = datetime.date(now.year, *N.DEADLINE)
    if now <= deadline:
        return []
    start = (datetime.date(now.year, *N.DEADLINE_FROM) - N.DAY0).days + 1
    end = (deadline - N.DAY0).days + 1
    trades = [tr for tr in x.save["trades"] if start <= tr["day"] <= end
              and any(x.org(sd["team"]) in x.rec for sd in tr["sides"])]
    if len(trades) < 3:
        return []
    out = []
    pub = end + 1
    age = (now - deadline).days
    fresh = max(0.25, 1 - age / 21)
    if x.at == {}:  # (standings unknown: a club that took on more big-league value than it gave is a buyer)
        net = collections.Counter()
        for tr in trades:
            for i, sd in enumerate(tr["sides"]):
                v = sum(x.value(k) for k in sd["players"] if x.in_majors(k))
                net[x.org(sd["team"])] -= v
                net[x.org(tr["sides"][1 - i]["team"])] += v
        x.guess = {t: v > 0.05 for t, v in net.items()}
    nets = [(tr, x.trade_net(tr, 0), x.trade_net(tr, 1)) for tr in trades]
    per = collections.defaultdict(list)
    for tr, s0, s1 in nets:
        for s in (s0, s1):
            if s["team"] in x.rec:
                per[s["team"]].append((tr, s))
    clubs = sorted(per, key=lambda t: -sum(s["rel"] * max(s["got_w"], s["gave_w"]) for _, s in per[t]))

    def club_score(t):
        return sum(s["rel"] * max(s["got_w"], s["gave_w"]) for _, s in per[t])

    def deal_words(s):
        got = listed([x.name(k) for k in sorted(s["got"], key=x.value, reverse=True)[:2]])
        gave = listed([x.name(k) for k in sorted(s["gave"], key=x.value, reverse=True)[:2]])
        return got, gave

    # winners, losers, stood pat
    # (every club that dealt is graded: the winners and losers written up, the rest in a line each)
    # (the grades below: winners B+ and up, losers C and down, the rest in between)
    winners = [t for t in clubs if club_score(t) >= 0.08]
    losers = [t for t in reversed(clubs) if club_score(t) < -0.08 and t not in winners]
    between = [t for t in clubs if t not in winners and t not in losers]

    def club_grade(t):
        z = club_score(t)
        return next(g for lim, g in ((0.3, "A"), (0.15, "A-"), (0.08, "B+"), (0.03, "B"), (-0.03, "B-"),
                                     (-0.08, "C+"), (-0.15, "C"), (-0.3, "D"), (-9e9, "F")) if z >= lim)

    def biggest(t, sign=0):
        """the club's biggest deal (by the most value moved), among those that went its way (sign 1), against it
        (-1) or either"""
        ds = [z for z in per[t] if sign == 0 or (z[1]["rel"] > 0) == (sign > 0)] or per[t]
        return max(ds, key=lambda z: max(z[1]["got_w"], z[1]["gave_w"]))[1]
    pat = [t for t in x.rec if t not in per and x.contending(t) and x.needs(t)] if x.at != {} else []
    pat.sort(key=lambda t: x.gb(t))
    pat = pat[:4]
    blocks = [("p", pick_new_dl(pub, "The deadline has come and gone. Here's how the clubs that dealt did, and who sat it out.",
                         f"{cap(N._num(len(trades)))} deal{'s' if len(trades) != 1 else ''} involving big-league clubs went through in the last weeks before "
                         "the deadline. Some clubs did better than others.",
                         "Every contender wanted something at the deadline. Not everyone got it.",
                         "The deadline has passed. Here's who helped themselves and who didn't.",
                         "Now that the dust has settled, here's how every club that dealt came out.",
                         "Deadline day is over. Grading the buyers, the sellers and the ones who stood still."))]
    def player_bit(k):
        """ "Andy McDonald, a 28-year-old center fielder hitting .290 with ..." """
        age, ln, d = x.age(k), x.line(k, suffix=False), x.describe(k)
        who = f"{x.name(k)}, {an(age)} {age}-year-old {d}" if age else f"{x.name(k)}, {'an' if d[0] in 'aeiou' else 'a'} {d}"
        if ln:
            v = verb_line(x, k, ln, present=True)
            if v.startswith(("is hitting ", "is batting ")):
                who += " " + v[3:]
            elif v.startswith("has hit "):
                who += " who has " + v[4:]
            elif v.startswith("is "):
                who += " who's " + v[3:]
            elif v.startswith("has "):
                who += " with " + v[4:]
            else:
                who += " who " + v
        return who

    def situation(t):
        """ "At 45-38, 2 games back in the AL East," or "" when the standings aren't known """
        if x.at is None or x.org(t) not in x.at:
            return ""
        return f"{x.record(t)}, {x.standing(t)}"

    def winner_text(t):
        deals = per[t]
        s_ = biggest(t, 1)
        got = sorted(s_["got"], key=x.value, reverse=True)
        gave = sorted(s_["gave"], key=x.value, reverse=True)
        if not got:
            return ""
        star, rest = got[0], got[1:]
        cost = listed([x.name(k) for k in gave]) or "very little"
        sit = situation(t)
        seed = f"{pub}{t}w"
        racing = x.contending(t)
        bits = []
        farm_line = bool(re.search(r"\((?:AAA|AA|A|Rookie)\)", x.line(star, suffix=False) or ""))
        if racing and (not x.in_majors(star) or farm_line):
            bits.append((f"At {sit}, the {x.club(t)} " if sit else f"The {x.club(t)} ") +
                        f"added {player_bit(star)}, for {cost}.")
            bits.append(pick_new_dl(seed + "z", *(("He's depth more than stretch-run help, but the price was right.",
                             "It's a depth move, made at a fair price.", "He's in the minors for now, but he didn't cost much.",
                             "He may not help this year, but the cost was low.")
                                                  if (x.age(star) or 0) >= 27 else (
                             "He's a prospect, not stretch-run help, but the price was right.",
                             "Not help for this year, but a good piece to have, and he didn't cost much.",
                             "It's a deal for later, made at a fair price.",
                             "He won't help this year, but the cost was low.", "A long-term piece at a short-term price.",
                             "It's about the future, and it didn't cost much."))))
        elif racing:
            bits.append(pick_new_dl(seed, (f"At {sit}, the {x.club(t)} went out and got " if sit else f"The {x.club(t)} went out and got ")
                             + player_bit(star) + ".",
                             f"The {x.club(t)} needed help for the stretch" + (f" ({sit})" if sit else "") +
                             f" and found it in {player_bit(star)}.",
                             f"The {x.club(t)}" + (f" ({sit})" if sit else "") + f" landed {player_bit(star)}.",
                             f"Going for it" + (f" at {x.record(t)}" if sit else "") + f", the {x.club(t)} added "
                             f"{player_bit(star)}.",
                             f"The {x.club(t)}" + (f" ({sit})" if sit else "") + f" brought in {player_bit(star)}.",
                             f"Help arrived for the {x.club(t)}" + (f" ({sit})" if sit else "") + f": {player_bit(star)}."))
            bits.append(pick_new_dl(seed + "c", f"All it cost was {cost}.", f"The price: {cost}.",
                             f"{cap(cost)} went the other way, a fair price for a contender.", f"They gave up {cost}.",
                             f"It cost them {cost}.", f"{cap(cost)} {'were' if ' and ' in cost else 'was'} the cost."))
            bits.append(pick_new_dl(seed + "z", f"{x.name(star)} makes them better right now.",
                             "It's the kind of move a team in the race should make.",
                             f"They're a better team than they were a week ago.", f"It's an upgrade for the stretch.",
                             f"The {x.club(t)} got better.", "It's a real boost for the stretch run."))
        else:
            after, fa = x.control(star)
            bits.append(pick_new_dl(seed, (f"At {sit}, the {x.club(t)} sold, " if sit else f"The {x.club(t)} sold, ") +
                             f"turning {cost} into {player_bit(star)}.",
                             f"Selling" + (f" at {x.record(t)}" if sit else "") + f", the {x.club(t)} moved "
                             f"{cost} for {player_bit(star)}.",
                             f"The {x.club(t)}" + (f" ({sit})" if sit else "") + f" cashed in {cost} for "
                             f"{player_bit(star)}.",
                             f"Looking ahead, the {x.club(t)} turned {cost} into {player_bit(star)}.",
                             f"The {x.club(t)}" + (f" ({sit})" if sit else "") + f" traded {cost} and got {player_bit(star)}.",
                             f"The {x.club(t)}" + (f" ({sit})" if sit else "") + f" sold {cost} for {player_bit(star)}."))
            if after >= 2:
                bits.append(pick_new_dl(seed + "c", f"{x.last(star)} is under club control through {fa}, which is what a "
                                             "seller wants.",
                                 f"They control {x.last(star)} through {fa}.",
                                 f"With {x.last(star)} signed up through {fa}, the payoff can wait.",
                                 f"{x.last(star)} is theirs through {fa}.", f"They have {x.last(star)} for years: through {fa}.",
                                 f"{x.last(star)} won't be a free agent until after {fa}."))
            bits.append(pick_new_dl(seed + "z", "A good haul for a club looking ahead.", "That's how a seller does it.",
                             "They come out of the deadline better set up for next year.", "Next year looks a little brighter.",
                             "It's a smart sell.", "They sold well."))
        if rest:
            bits.insert(1, f"They also got {listed([x.name(k) for k in rest])} in the deal.")
        if len(deals) > 1:
            bits.append(f"It was one of {N._num(len(deals))} deals they made.")
        return " ".join(bits)

    def loser_text(t):
        deals = per[t]
        s_ = biggest(t, -1)
        got = sorted(s_["got"], key=x.value, reverse=True)
        gave = sorted(s_["gave"], key=x.value, reverse=True)
        if not gave:
            return ""
        lost = gave[0]
        back = listed([x.name(k) for k in got]) or "nothing of note"
        sit = situation(t)
        seed = f"{pub}{t}l"
        racing = x.contending(t)
        bits = []
        if racing:
            bits.append(pick_new_dl(seed, (f"At {sit}, the {x.club(t)} are in the race, " if sit else
                                    f"The {x.club(t)} are in the race, ") + f"but they gave up {player_bit(lost)}.",
                             f"The {x.club(t)}" + (f" ({sit})" if sit else "") + f" parted with {player_bit(lost)}.",
                             f"The {x.club(t)}" + (f" ({sit})" if sit else "") + f" let go of {player_bit(lost)}.",
                             f"The {x.club(t)}" + (f" ({sit})" if sit else "") + f" gave up {player_bit(lost)}.",
                             f"Losing {player_bit(lost)} hurts the {x.club(t)}" + (f" ({sit})." if sit else "."),
                             f"The {x.club(t)}" + (f" ({sit})" if sit else "") + f" said goodbye to {player_bit(lost)}."))
            bits.append(pick_new_dl(seed + "b", f"What came back, {back}, doesn't help much this season.",
                             f"{cap(back)} {'are' if ' and ' in back else 'is'} a thin return for a team trying to win now.",
                             f"In return: {back}. That's not the help a contender needs.", f"They got {back} back, which won't move the needle now.",
                             f"{cap(back)} won't help much this year.", f"The return, {back}, is light for a contender."))
        else:
            after_l, fa_l = x.control(lost)
            at_rec = f" at {x.record(t)}" if sit else ""
            if pick_new_dl(seed, 0, 1):
                bits.append(f"The {x.club(t)} were sellers{at_rec}, and the biggest piece they moved was "
                            f"{player_bit(lost)}.")
                bits.append(f"The return, {back}, isn't much" + (
                    f" for a player they controlled through {fa_l}." if after_l >= 1 else "."))
            else:
                bits.append(f"Selling made sense for the {x.club(t)}{at_rec}. But they moved {player_bit(lost)}, and "
                            f"got back only {back}.")
                if after_l >= 1:
                    bits.append(f"{x.last(lost)} was under club control through {fa_l}.")
        return " ".join(bits)

    def pat_text(t):
        need = x.needs(t)
        sit = situation(t)
        what = listed([NEED_WORDS.get(r, r) for r in need[:2]])
        seed = f"{pub}{t}p"
        q = f"{'is still the question' if len(need[:2]) == 1 else 'are still the questions'}"
        at = f" ({sit})" if sit else ""
        return pick_new_dl(seed, (f"At {sit}, the {x.club(t)} " if sit else f"The {x.club(t)} ") +
                    f"didn't make a move, with {what} still a question.",
                    f"Nothing doing for the {x.club(t)}{at}. They're the same team they were a week ago, {what} "
                    "included.",
                    f"The {x.club(t)} were in the race{at} and held onto what they had. {cap(what)} {q}.",
                    f"The {x.club(t)}{at} sat the deadline out, {what} and all.",
                    f"No deals for the {x.club(t)}{at}; they'll ride with this roster, {what} included.",
                    f"The {x.club(t)}{at} let the deadline pass without a trade. {cap(what)} {q}.",
                    f"The {x.club(t)}{at} kept their prospects and their roster as is. {cap(what)} {q}.",
                    f"Quiet deadline for the {x.club(t)}{at}: no additions, with {what} still unsettled.",
                    f"The {x.club(t)}{at} decided against buying, even with {what} unresolved.")

    def between_text(t):
        """a line for a club that came out about even: its biggest deal"""
        s_ = biggest(t)
        got = sorted(s_["got"], key=x.value, reverse=True)
        gave = sorted(s_["gave"], key=x.value, reverse=True)
        sit = situation(t)
        g_ = listed([x.name(k) for k in got[:2]]) or "nothing of note"
        v_ = listed([x.name(k) for k in gave[:2]]) or "nothing of note"
        seed = f"{pub}{t}e"
        n_ = len(per[t])
        more = f" It was one of {N._num(n_)} deals they made." if n_ > 1 else ""
        return pick_new_dl(seed, f"The {x.club(t)}" + (f" ({sit})" if sit else "") + f" got {g_} for {v_}. "
                                 "About even." + more,
                           f"The {x.club(t)}" + (f" ({sit})" if sit else "") + f" swapped {v_} for {g_}, a fair "
                           "trade." + more,
                           f"The {x.club(t)}" + (f" ({sit})" if sit else "") + f" traded {v_} for {g_}, and neither "
                           "side gave much ground." + more,
                           f"A wash for the {x.club(t)}" + (f" ({sit})" if sit else "") + f": {v_} out, {g_} in." + more)

    for title, clubs_, fn in (("Winners", winners, winner_text), ("Losers", losers, loser_text),
                              ("In between", between, between_text), ("Sat it out", pat, pat_text)):
        paras = [(t, fn(t)) for t in clubs_]
        paras = [(t, p_) for t, p_ in paras if p_]
        if paras:
            blocks.append(("h", title))
            blocks.append(("ol", [(x.full(t) + ("" if title == "Sat it out" else f": {club_grade(t)}"), p_)
                                  for t, p_ in paras]))
    head = pick_new_dl(pub, "Deadline winners and losers", "Who won the trade deadline?",
                "The trade deadline: winners, losers and the clubs that sat it out" if pat else
                "The trade deadline: winners and losers", "Grading the deadline", "The deadline report card",
                "Deadline grades: who helped themselves")
    body = ("Winners: " + listed([x.club(t) for t in winners]) + "." if winners else "") + \
           (" Losers: " + listed([x.club(t) for t in losers]) + "." if losers else "")
    out.append((("Trade deadline", head, "Grading every club that made a deal" + (
                     ", and the contenders that didn't." if pat else "."), pub,
                 winners + losers, [k for tr, _, _ in nets for sd in tr["sides"] for k in sd["players"]], blocks), head, body.strip() or "How every club did at the deadline.",
                N.WEIGHTS["trade"] * 2.2 * fresh))

    # every deal ranked, the biggest first: a headline for each (the best player and where he went), the day, what
    # each club gave up and a first impression with its reason; the smaller ones in a line each; each with its story
    ranked = sorted(nets, key=lambda z: sum(x.value(k) for sd in z[0]["sides"] for k in sd["players"]))
    ranked.reverse()
    blocks = [("p", "Every deal a big-league club made in the run-up to the deadline, the biggest first: what each club "
                    "gave up, how long it's controlled for and who came out ahead.")]

    def when(tr):
        d = N.day(tr["day"])
        return f"{N.AP_MONTHS[d.month - 1]} {d.day}"

    def deal_head(s0, s1):
        """ "Jay Gibbons to the Brewers" (and the other side's best when he's close to it)"""
        top = [(max(s["got"], key=x.value), s) for s in (s0, s1) if s["got"]]
        top.sort(key=lambda z: -x.value(z[0]))
        if not top:
            return f"{x.club(s0['team'])} and {x.club(s1['team'])}"
        k, s = top[0]
        head = f"{x.name(k)} to the {x.club(s['team'])}"
        if len(top) > 1 and x.value(top[1][0]) >= 0.7 * x.value(k):
            head += f", {x.name(top[1][0])} to the {x.club(top[1][1]['team'])}"
        return head

    def impression(s0, s1):
        best = max((s0, s1), key=lambda s: s["rel"])
        other = s1 if best is s0 else s0
        k_b = max(best["got"], key=x.value, default=None)
        k_o = max(other["got"], key=x.value, default=None)
        if best["rel"] <= 0.1 or k_b is None:
            pair = [k for k in (k_b, k_o) if k is not None]
            sd_ = zlib.crc32(f"{s0['team']}{s1['team']}{len(s0['got'])}".encode())
            lead_ = ("First impression: a fair deal for both sides", "First impression: nobody got fleeced here",
                     "First impression: about as even as these get", "First impression: a fair swap",
                     "First impression: hard to pick a winner")[sd_ % 5]
            if len(pair) < 2:
                return lead_ + "."
            a_, b_ = x.name(pair[0]), x.name(pair[1])
            tail = (f"{a_} and {b_} are about even", f"{a_} and {b_} are similar players right now",
                    f"neither {a_} nor {b_} stands out over the other", f"{a_} and {b_} grade out about the same")
            tail = [z for z in tail if not ("even" in lead_ and "even" in z)]
            return f"{lead_}; {tail[(sd_ // 5) % len(tail)]}."
        if k_o is None or x.value(k_b) >= 1.1 * x.value(k_o):
            why = pick_new_dl(f"{best['team']}{k_b}why", f"they got the best player in the deal, {x.name(k_b)}",
                              f"{x.name(k_b)} is the best player in it", f"{x.name(k_b)} was the prize",
                              f"the top talent, {x.name(k_b)}, went their way", f"{x.name(k_b)} was the best player to move",
                              f"they came away with {x.name(k_b)}")
        elif x.control(k_b)[0] > x.control(k_o)[0]:
            why = f"{x.name(k_b)} comes with more years of club control"
        elif (x.age(k_b) or 30) < (x.age(k_o) or 30):
            why = f"{x.name(k_b)} is the younger player"
        else:
            why = f"{x.name(k_b)} fits where they are better"
        sd_ = zlib.crc32(f"{best['team']}{other['team']}{len(best['got'])}".encode())
        lead_ = pick_new_dl(sd_, f"First impression: the {x.club(best['team'])} come out ahead",
                            f"First impression: the edge goes to the {x.club(best['team'])}",
                            f"First impression: advantage {x.club(best['team'])}",
                            f"First impression: the {x.club(best['team'])} did better here",
                            f"First impression: the {x.club(best['team'])} win this one",
                            f"Early verdict: the {x.club(best['team'])}",
                            f"For now, the {x.club(best['team'])} have the better end")
        return f"{lead_}; {why}."

    items, rest = [], []
    for i, (tr, s0, s1) in enumerate(ranked):
        art = x.trade_art.get(id(tr))
        if i < 12:
            bits = []
            for s in (s0, s1):
                gave = listed([f"{x.db.pos(k)} {x.name(k)}".strip() + (
                    f" (through {x.control(k)[1]})" if x.control(k)[0] else " (free agent after the season)")
                               for k in s["gave"]]) or "nothing"
                bits.append(f"{x.club(s['team'])} give up: {gave}.")
            items.append((f"{i + 1}. {deal_head(s0, s1)}",
                          f"{when(tr)}: " + " ".join(bits) + " " +
                          impression(s0, s1), art,
                          [(x.club(sd["team"]), sd["grade"]) for sd in (s0, s1) if sd.get("grade")]))  # (badges)
        else:
            got = [(max(s["got"], key=x.value), s) for s in (s0, s1) if s["got"]]
            got.sort(key=lambda z: -x.value(z[0]))
            if len(got) == 2:
                line = (f"The {x.club(got[0][1]['team'])} get {x.name(got[0][0])} from the {x.club(got[1][1]['team'])} "
                        f"for {x.name(got[1][0])} ({when(tr)})")
            elif got:
                line = f"The {x.club(got[0][1]['team'])} get {x.name(got[0][0])} ({when(tr)})"
            else:
                line = f"{x.club(s0['team'])} and {x.club(s1['team'])} ({when(tr)})"
            rest.append((line, art))
    blocks.append(("ol", items))
    if rest:
        blocks.append(("h", "The rest"))
        blocks.append(("ul", rest))
    head = pick_new_dl(pub + 1, "The deadline's deals, ranked", "Ranking every deadline deal", "Every deadline deal, best to worst",
                       "The deadline trades, ranked", "How the deadline deals stack up", "Deadline deals: the rankings")
    teams = list({s["team"] for _, s0, s1 in nets for s in (s0, s1) if s["team"] in x.rec})[:6]
    out.append((("Trade deadline", head, f"All {len(ranked)} of them, the biggest first.", pub, teams,
                 [k for tr, _, _ in ranked for sd in tr["sides"] for k in sd["players"]], blocks),
                head, f"All {len(ranked)} deals, from the biggest down.", N.WEIGHTS["trade"] * 1.2 * fresh))

    # superlatives
    sup = []
    rentals = [(x.value(k), k, s) for _, s0, s1 in nets for s in (s0, s1) for k in s["got"]
               if x.contending(s["team"]) and x.control(k)[0] == 0]
    if rentals and max(rentals, key=lambda z: z[0])[0] >= 0.4:
        v, k, s = max(rentals, key=lambda z: z[0])
        sup.append(("Best rental", f"{x.name(k)} to the {x.club(s['team'])}. "
                                   + (f"He {verb_line(x, k, x.line(k, suffix=False), present=True)}. ".replace("He is ", "He's ") if x.line(k)
                                      else "") + x.control_text(k)))
    pen = collections.Counter()
    for _, s0, s1 in nets:
        for s in (s0, s1):
            pen[s["team"]] += sum(x.value(k) for k in s["got"] if x.role(k)[0] == "RP")
    if pen and max(pen.values()) > 0.3:
        t = max(pen, key=pen.get)
        rps = [k for _, s0, s1 in nets for s in (s0, s1) if s["team"] == t for k in s["got"] if x.role(k)[0] == "RP"]
        sup.append(("Biggest bullpen haul" if len(rps) > 1 else "Biggest bullpen pickup", f"The {x.club(t)}, who added {listed([x.name(k) for k in rps])}."))
    young = collections.Counter()
    for _, s0, s1 in nets:
        for s in (s0, s1):
            if not x.contending(s["team"]):
                young[s["team"]] += sum(x.value(k) for k in s["got"] if (x.age(k) or 30) <= 26)
    if young and max(young.values()) > 0.2:
        t = max(young, key=young.get)
        ks = [k for _, s0, s1 in nets for s in (s0, s1) if s["team"] == t for k in s["got"] if (x.age(k) or 30) <= 26]
        sup.append(("Best haul for the future", f"The {x.club(t)}: {listed([f'{x.name(k)} ({x.age(k)})' for k in ks])}."))
    blocked = None
    for tr, s0, s1 in nets:
        for s in (s0, s1):
            dv = x.db.teams.get(s["team"], {}).get(5)
            for k in s["got"]:
                role, hand, closer = x.role(k)
                key = "CL" if closer else role
                for r in x.rec:
                    if r != s["team"] and x.db.teams.get(r, {}).get(5) == dv and x.contending(r) and \
                            key in x.needs(r) and x.contending(s["team"]) and x.value(k) >= 0.4:
                        if not blocked or x.value(k) > x.value(blocked[1]):
                            blocked = (s["team"], k, r)
    if blocked:
        t, k, r = blocked
        sup.append(("Kept him from a rival", f"The {x.club(t)} got {x.name(k)}, the kind of {x.describe(k)} the "
                                             f"{x.club(r)}, in the same division, still need."))
    busy = max(per, key=lambda t: len(per[t]))
    if len(per[busy]) >= 3:
        sup.append(("Busiest", f"The {x.club(busy)}, with {N._num(len(per[busy]))} deals."))
    biggest = max(((x.value(k), k, s) for _, s0, s1 in nets for s in (s0, s1) for k in s["got"]), default=None,
                  key=lambda z: z[0])
    if biggest:
        v, k, s = biggest
        sup.append(("Biggest name moved", f"{x.name(k)}, now with the {x.club(s['team'])}."))
    if sup:
        head = pick_new_dl(pub + 2, "Deadline superlatives", "The deadline's best, biggest and boldest",
                    "Handing out awards for the deadline's deals", "The deadline, by the superlatives", "Deadline awards",
                    "The deadline's standouts")
        out.append((("Trade deadline", head, "The best rental, the biggest bullpen haul and more.", pub, [],
                     [k for tr, _, _ in nets for sd in tr["sides"] for k in sd["players"]],
                     [("p", "A few awards for the deals made before the deadline.")] +
                     [b for title, text in sup for b in (("h", title), ("p", text))]), None, None, 0))

    # each busy club's deals ranked (the four busiest with three or more)
    for t in sorted((t for t in per if len(per[t]) >= 3), key=lambda t: -len(per[t]))[:4]:
        items, used = [], []
        for i, (tr, s) in enumerate(sorted(per[t], key=lambda z: z[1]["rel"])):
            got, gave = deal_words(s)
            used.append(grade_blurb(x, s, None, f"{tr['day']}{t}", avoid=used))
            items.append((f"{len(per[t]) - i}. {got or 'nothing'} for {gave or 'nothing'} ({s['grade']})",
                          " ".join([used[-1]] +
                                   grade_reasons(x, s, not any(x.in_majors(k) for k in s["got"] + s["gave"]),
                                                 f"{tr['day']}{t}"))))
        head = f"Ranking {x.poss(t)} {N._num(len(per[t]))} deadline deals"
        out.append((("Trade deadline", head, "From worst to best.", pub, [t], [k for tr, _ in per[t] for sd in tr["sides"] for k in sd["players"]], [
            ("p", pick_new_dl(f"{x.year}{t}busy",
                       f"The {x.full(t)}{x.paren(t)} were among the busiest clubs at the deadline. Here are their deals, "
                       "from worst to best.",
                       f"Few clubs dealt more than the {x.full(t)}{x.paren(t)}. Their deals, from worst to best:",
                       f"The {x.full(t)}{x.paren(t)} kept the phones busy. How their {N._num(len(per[t]))} deals "
                       "rank, worst first:",
                       f"Nobody can accuse the {x.full(t)}{x.paren(t)} of sitting still. Their deals, from worst "
                       "to best:",
                       f"The {x.full(t)}{x.paren(t)} were busy. Their deals, ranked from worst to best:",
                       f"A busy deadline for the {x.full(t)}{x.paren(t)}. Here's each deal, worst to best:"))] + [("ol", items)]), head,
            f"The {x.club(t)} made {N._num(len(per[t]))} deals. How they rank.", N.WEIGHTS["trade"] * 0.6 * fresh))

    # bigger roles: the sellers' next men up, and the call-ups since the deadline
    lines = []
    for tr, s0, s1 in nets:
        for s in (s0, s1):
            t = s["team"]
            if t not in x.rec or x.contending(t):
                continue
            for k in s["gave"]:
                role = x.role(k)[0]
                if not role or x.value(k) < 0.35 or not x.service(k):  # (a big-leaguer of note)
                    continue
                mates = [m for m in x.cn["roster_of"].get(t, []) if m not in s["got"] and m != k and
                         x.role(m)[0] == role and (x.age(m) or 99) <= 27 and x.service(m) <= 3]
                if not mates:
                    continue
                m = max(mates, key=x.value)
                what = ("innings in the rotation" if role == "SP" else "the late innings" if role == "RP" else
                        f"the at-bats {'in' if role in ('LF', 'CF', 'RF') else 'at'} {NEED_WORDS.get(role, role)}")
                lines.append((x.value(m), t, m, k, what))
    calls = [mv for mv in x.save["moves"] if end < mv["day"] <= end + 21 and mv["team"] in x.rec
             and x.service(mv["player"]) <= 1]
    if lines or calls:
        blocks = [("p", "Every veteran who moves at the deadline leaves a job open behind him. These are the young "
                        "players who stand to get it.")]
        seen = set()
        for v, t, m, k, what in sorted(lines, key=lambda z: -z[0])[:8]:
            if m in seen:
                continue
            seen.add(m)
            age = x.age(m)
            blocks.append(("h", f"{x.name(m)}, {x.club(t)}"))
            ag_ = f", {age}," if age else ""
            blocks.append(("p", pick_new_dl(f"{t}{m}nx", f"With {x.name(k)} gone, {x.name(m)}{ag_} should get {what}. ",
                                     f"{x.name(m)}{ag_} is the likely replacement for {x.name(k)} and should get {what}. ",
                                     f"{x.name(k)}'s departure opens the door for {x.name(m)}{ag_[:-1] if ag_ else ''}"
                                     f", who should get {what}. ",
                                     f"Trading {x.name(k)} clears the way for {x.name(m)}{ag_}"
                                     f" to get {what}. ",
                                     f"Next up for {what}: {x.name(m)}{ag_[:-1] if ag_ else ''}, with {x.name(k)} gone. ",
                                     f"{x.name(m)}{ag_} steps in for {x.name(k)} and should get {what}. ") + (f"He {verb_line(x, m, x.line(m, suffix=False), present=True)}. ".replace("He is ", "He's ")
                                                      if x.line(m, suffix=False) else "") +
                           x.control_text(m)))
        if calls:
            blocks.append(("h", "Called up since the deadline"))
            blocks.append(("ul", [f"{x.name(mv['player'])}, {x.describe(mv['player'])}, {x.full(mv['team'])}"
                                  for mv in calls[:8]]))
        head = pick_new_dl(pub + 3, "After the deadline, young players get their shot",
                    "Deadline fallout: who gets a bigger role", "The sellers' deals open doors for the kids",
                    "New jobs after the deadline: the next men up", "Who replaces the players who were traded",
                    "Deadline fallout: new roles", "Opportunity knocks after the deadline")
        out.append((("Trade deadline", head, "The next men up on the clubs that sold.", pub + 1,
                     list({t for _, t, _, _, _ in lines})[:4], [m for _, _, m, _, _ in lines] +
                     [k for _, _, _, k, _ in lines] + [mv["player"] for mv in calls], blocks), head,
                    "The young players the sellers' deals opened jobs for.", N.WEIGHTS["trade"] * 0.8 * fresh))
    return out


# ---- the games ------------------------------------------------------------------------------------------------------
def halves(g):
    """[(inning, "top"|"bottom", team, runs)], every half with runs, from the line score. A long game's line keeps
    the first eight innings and the last; the ones between come out of the score, as one half a club (inning 9)."""
    al, hl = list(g.get("aline") or []), list(g.get("hline") or [])
    if len(al) < 9:
        return None
    n = g["innings"]
    if n > 9:
        mid_a, mid_h = g["ar"] - sum(al), g["hr"] - sum(hl)
        if mid_a < 0 or mid_h < 0:
            return None
        order = [(i + 1, al[i], hl[i] if i < len(hl) else 0) for i in range(8)]
        order.append((9, mid_a, mid_h))  # (9th to the next-to-last: both clubs' runs there, their order unknown)
        order.append((n, al[8], hl[8] if len(hl) > 8 else 0))
    else:
        if sum(al) != g["ar"] or sum(hl) != g["hr"]:
            return None
        order = [(i + 1, al[i], hl[i] if i < len(hl) else 0) for i in range(9)]
    out = []
    for inn, ra, rh in order:
        if inn == 9 and n > 9 and ra and rh:
            out.append((9, "both", None, (ra, rh)))
            continue
        if ra:
            out.append((inn, "top", g["away"], ra))
        if rh:
            out.append((inn, "bottom", g["home"], rh))
    return out


def game_flow(x, g, seed):
    """A few sentences on how the game went, from the line score: who scored first, every tie and lead change, the
    big innings and the last word (a long back-and-forth one's middle in a sentence)"""
    hs = halves(g)
    if hs is None:
        return ""
    if not hs:
        return "Neither club scored."
    a, h = g["away"], g["home"]
    w = a if g["ar"] > g["hr"] else h
    loser = h if w == a else a
    score = {a: 0, h: 0}
    said = []  # (priority, team, sentence with {T} for the club)
    opened = False
    long_game = g["innings"] > 10
    shapes = []  # (the ways of saying it used so far: the same verb twice in a row reads badly)
    shape = lambda o: " ".join(re.sub(r"\{T\}|\{t\}|[\d-]+|\b(?:one|two|three|four|five|six|seven|eight|nine|ten)\b",
                                      "#", str(o)).split()[:3])

    def pick(sd, *opts):  # (a line not shaped like the last two, while there's another)
        n_ = zlib.crc32(str(sd).encode())
        order = [opts[(n_ + j) % len(opts)] for j in range(len(opts))]
        o_ = next((z for z in order if shape(z) not in shapes[-2:]), order[0])
        shapes.append(shape(o_))
        return o_
    if len(hs) == 1 and hs[0][0] >= 9:  # (scoreless until the end)
        inn, half, t, r = hs[0]
        when = f"the {'bottom of the ' if half == 'bottom' else 'top of the '}{inning(inn)}" if inn == 9 else \
            f"the {inning(inn)}"
        return pick(seed, f"It was scoreless until {when}, when {x.city(t)} pushed across "
                          f"{'the winning run' if r == 1 else runs_word(r)}.",
                    f"Neither club scored until {when}. {cap(x.city(t))} finally broke through with {runs_word(r)}.",
                    f"The pitchers ruled until {when}, when {x.city(t)} scored {runs_word(r)}.",
                    f"Zeros filled the scoreboard until {when}; then {x.city(t)} got {runs_word(r)}.",
                    f"Runs were scarce: nothing until {x.city(t)} scored {runs_word(r)} in {when}.",
                    f"A pitchers' duel until {when}, when {x.city(t)} finally scored {runs_word(r)}.")
    for n, (inn, half, t, r) in enumerate(hs):
        if half == "both":  # (both clubs scored somewhere from the 9th to the next-to-last inning)
            score[a] += r[0]
            score[h] += r[1]
            lead = a if score[a] > score[h] else h if score[h] > score[a] else None
            state = (f"tied {score[a]}-{score[a]}" if lead is None else
                     f"{max(score.values())}-{min(score.values())} {x.city(lead)}")
            said.append(dict(pr=2, t=None, line=f"{cap(x.city(a))} and {x.city(h)} traded runs in the late innings, "
                                                 f"and it was {state} going into the {N._ord(g['innings'])}.",
                             start=None, end=(score[a], score[h]), inn=inn, half="top"))
            continue
        o = h if t == a else a
        start = (score[a], score[h])
        before = score[t] - score[o]
        score[t] += r
        after = score[t] - score[o]
        when = ("in the first inning" if inn == 1 else "in the late innings" if inn == 9 and long_game else
                f"in the {'bottom of the ' if half == 'bottom' and inn >= 9 else ''}{inning(inn)}")
        s = f"{score[t]}-{score[o]}"
        k = f"{seed}{n}"
        last_one = n == len(hs) - 1
        line, pr = None, 1
        if n == 0:
            line, pr = pick(k, f"{{T}} struck first with {runs_word(r)} {when}.",
                            f"{{T}} got on the board first, scoring {runs_word(r)} {when}.",
                            f"{{T}} opened the scoring {when}" + (f" with {runs_word(r)}." if r > 1 else "."),
                            f"{{T}} drew first blood {when}" + (f", scoring {runs_word(r)}." if r > 1 else "."),
                            f"{{T}} jumped in front {when}" + (f" with {runs_word(r)}." if r > 1 else "."),
                            f"{{T}} scored first, {runs_word(r)} {when}.", f"{{T}} got things started {when}" + (f" with {runs_word(r)}." if r > 1 else ".")), 3
        elif before < 0 and after == 0:
            line, pr = pick(k, f"{{T}} tied it {s} {when}.", f"{{T}} pulled even at {s} {when}.",
                            f"{{T}} came back {when} to tie it at {score[t]}.",
                            f"{{T}} got even at {s} {when}.", f"{{T}} evened it {when}, {s}.", f"{{T}} knotted it at {s} {when}."), 2
        elif before <= 0 < after and r >= 4 and when.startswith("in the ") and "late" not in when:
            line, pr = pick(k, f"{'An' if N._num(r)[0] in 'aeiou' else 'A'} {N._num(r)}-run {when[7:]} put {{t}} ahead {s}.",
                            f"{{T}} scored {N._num(r)} {when} to go ahead {s}.",
                            f"{{T}} took over with {N._num(r)} runs {when}, going up {s}.",
                            f"{{T}} put up {N._num(r)} {when} to grab {an(s)} {s} lead.", f"{N._num(r).capitalize()} runs {when} put {{t}} ahead {s}.",
                            f"{{T}} surged ahead {s} with {N._num(r)} {when}."), 2
        elif before <= 0 < after:
            line, pr = pick(k, f"{{T}} went ahead {s} {when}" + (f" with {runs_word(r)}." if r > 1 else "."),
                            f"{{T}} took {an(score[t])} {s} lead {when}.",
                            f"{{T}} {'scored ' + runs_word(r) + ' to go' if r > 1 else 'went'} ahead {s} {when}.",
                            f"{{T}} moved in front {s} {when}.", f"{{T}} grabbed the lead {when}, {s}.", f"{{T}} pulled ahead {s} {when}."), 2
        elif r >= 3 and before > 0:
            if before >= 7:  # (it was over already)
                line = pick(k, f"{{T}} piled on with {N._num(r)} more {when}, {s}.",
                            f"{{T}} added {N._num(r)} more {when} to make it {s}.",
                            f"{N._num(r).capitalize()} more {when} made it {s}.")
            elif not opened and after >= 4:
                line = pick(k, f"{{T}} broke it open with {N._num(r)} more {when}.",
                            f"{'An' if N._num(r)[0] in 'aeiou' else 'A'} {N._num(r)}-run {inning(inn)} made it {s}.",
                            f"{{T}} pulled away with {N._num(r)} {when}, making it {s}.",
                            f"{{T}} blew it open {when}, scoring {N._num(r)} to make it {s}.", f"{{T}} broke the game open {when}: {N._num(r)} runs, {s}.",
                            f"{N._num(r).capitalize()} runs {when} put it away, {s}.")
                opened = True
            else:
                line = pick(k, f"{{T}} added {N._num(r)} more {when} to make it {s}.",
                            f"{{T}} tacked on {N._num(r)} {when}.", f"{{T}} padded the lead with {N._num(r)} {when}.",
                            f"{N._num(r).capitalize()} more {when} made it {s}.", f"{{T}} extended the lead to {s} {when}.", f"{{T}} kept adding on: {s} after {N._num(r)} {when}.")
        elif before < 0 and after <= -6:  # (too far behind for it to matter)
            line = pick(k, f"{{T}} scored {runs_word(r)} {when} to make it {score[o]}-{score[t]}.",
                        f"{{T}} got {'one' if r == 1 else N._num(r)} back {when}, but it was {score[o]}-{score[t]}.",
                        f"{{T}} got {runs_word(r)} {when}, making it {score[o]}-{score[t]}.",
                        f"{runs_word(r)[0].upper() + runs_word(r)[1:]} {when} made it {score[o]}-{score[t]}.")
        elif before < 0 and after < 0 and r >= 2:
            line = pick(k, f"{{T}} got {N._num(r)} back {when}, cutting it to {score[o]}-{score[t]}.",
                        f"{{T}} pulled within {N._num(-after)} with {runs_word(r)} {when}." if -after <= 3 else
                        f"{{T}} scored {runs_word(r)} {when}, but still trailed {score[o]}-{score[t]}.",
                        f"{{T}} chipped away with {runs_word(r)} {when}, making it {score[o]}-{score[t]}.",
                        f"{{T}} came back with {runs_word(r)} {when} to close to {score[o]}-{score[t]}.",
                        f"{{T}} trimmed the deficit to {score[o]}-{score[t]} {when}.", f"{runs_word(r)[0].upper() + runs_word(r)[1:]} {when} brought {{t}} within {score[o]}-{score[t]}.")
        elif last_one and 0 < before <= 4 and inn >= 7:
            line = pick(k, f"{{T}} added {runs_word(r)} {when}.",
                        f"{'An insurance run' if r == 1 else 'Insurance runs'} {when} made it {s}.",
                        f"{{T}} got {'one' if r == 1 else N._num(r)} more {when} for breathing room.",
                        f"{{T}} tacked on {runs_word(r)} {when}.",
                        f"{{T}} added on {when}, making it {s}.", f"{{T}} got some insurance {when}: {s}.")
        elif last_one and before < 0 and after < 0:
            line = pick(k, f"{{T}} scored {runs_word(r)} {when}, but it wasn't enough.",
                        f"{{T}} made it interesting with {runs_word(r)} {when}, but fell short.",
                        f"{{T}} rallied for {runs_word(r)} {when}, but came up short.", f"{{T}} got {runs_word(r)} {when}, too little, too late." if inn >= 7 else
                        f"{{T}} got {runs_word(r)} {when} and nothing after that.",
                        f"A late push brought {{t}} {runs_word(r)} {when}, but no more.", f"{{T}} scored {runs_word(r)} {when}; it wasn't enough.")
        elif before > 0:  # (a run or two more for the club ahead)
            line = pick(k, f"{{T}} added {runs_word(r)} {when} to make it {s}.", f"{{T}} made it {s} {when}.",
                        f"{{T}} stretched it to {s} {when}.", f"{{T}} pushed it to {s} {when}.", f"{{T}} added on {when}: {s}.", f"{{T}} kept going {when}, {s}.")
        elif before < 0:  # (a run back for the club behind)
            line = pick(k, f"{{T}} got one back {when}, making it {score[o]}-{score[t]}." if r == 1 else
                        f"{{T}} got {N._num(r)} back {when}, making it {score[o]}-{score[t]}.",
                        f"{{T}} cut it to {score[o]}-{score[t]} {when}.", f"{{T}} trimmed the gap to {score[o]}-{score[t]} {when}.",
                        f"{{T}} crept closer {when}, {score[o]}-{score[t]}.", f"{{T}} got closer {when}: {score[o]}-{score[t]}.",
                        f"{{T}} pulled within {score[o]}-{score[t]} {when}.")
        if line:
            said.append(dict(pr=3 if last_one or n == 0 else pr, t=t, line=line, start=start,
                             end=(score[a], score[h]), inn=inn, half=half))

    def bridge(e):
        """the score going into a half, when the story skipped how it got there"""
        sa, sh = e["start"]
        into = f"{'bottom' if e['half'] == 'bottom' else 'top'} of the {inning(e['inn'])}" if e["inn"] <= 9 else \
            N._ord(e["inn"])
        if sa == sh:
            return dict(pr=2, t=None, line=f"It was tied {sa}-{sh} going into the {into}.")
        lead = a if sa > sh else h
        return dict(pr=2, t=lead, line=f"{{T}} led {max(sa, sh)}-{min(sa, sh)} going into the {into}.")

    def bridged(es):
        out_, last = [], None
        for e in es:
            if last is not None and e.get("start") is not None and last.get("end") != e["start"]:
                out_.append(bridge(e))
            out_.append(e)
            last = e
        return out_
    # (keep it short: every run when there aren't many; else the first, the ties and lead changes and the last, with
    # the score where the story skips ahead; a long back-and-forth one's middle in a sentence)
    if len(said) > 6:
        said = bridged([z for z in said if z["pr"] > 1])
    if len(said) > 6:
        changes = len([z for z in said[1:-3] if z["pr"] == 2 and z.get("start") is not None])
        said = said[:1] + [dict(pr=2, t=None, line="It went back and forth from there" + (
            f", with {N._num(changes)} more {'tie or lead change' if changes == 1 else 'ties and lead changes'}."
            if changes else "."))] + said[-3:]
    out, prev = [], None
    for n, z in enumerate(said):
        t, line = z["t"], z["line"]
        T = ("They" if t is not None and t == prev and pick(f"{seed}{n}p", 0, 1) else cap(x.city(t))) if t else ""
        out.append(line.replace("{T}", T).replace("{t}", x.city(t) if t else ""))
        prev = t
    if min(g["ar"], g["hr"]) == 0:
        out.append(pick(seed + "z", f"{cap(x.city(loser))} never scored.",
                        f"{cap(x.city(loser))} never got on the board.", f"{cap(x.city(loser))} {'were' if x.city(loser).startswith('the ') else 'was'} shut out.",
                        f"{cap(x.poss(loser))} bats were silent all game.".replace("the ", "The ", 1)
                        if x.poss(loser).startswith("the ") else f"{cap(x.poss(loser))} bats were silent all game.",
                        f"{cap(x.city(loser))} couldn't push a run across.", f"{cap(x.city(loser))} came up empty."))
    for i_ in range(1, len(out)):  # (the same club opening two sentences in a row: "They" the second time)
        for t_ in (g["home"], g["away"]):
            nm_ = cap(x.city(t_)) + " "
            if out[i_ - 1].startswith(nm_) and not out[i_ - 1][len(nm_):].startswith("and ") and out[i_].startswith(nm_) and out[i_][len(nm_):][:1].islower() \
                    and not out[i_][len(nm_):].startswith("and "):
                out[i_] = "They " + out[i_][len(nm_):]
    return " ".join(out)


def ip(outs):
    """17 outs -> "5 2/3" """
    return f"{outs // 3}" + (f" {outs % 3}/3" if outs % 3 else "")


def bat_score(r):
    _, ab, runs, h, rbi, hr, bb, so = r[:8]
    return h + 2 * hr + rbi + 0.5 * runs + 0.3 * bb - 0.1 * (ab - h)


def pit_score(r):
    """Bill James's game score"""
    _, outs, h, runs, er, bb, so = r[:7]
    if h is None or runs is None:  # (a box from the saves: no hits or unearned runs; about a hit an inning)
        h, runs = outs // 3, er
    return 50 + outs + 2 * max(0, outs // 3 - 4) + so - 2 * h - 4 * er - 2 * (runs - er) - bb


def bat_words(x, r, sd="", second=False):
    """ "Juan Uribe went 3-for-4 with two home runs and four RBI", "Juan Uribe homered twice and drove in four" ...:
    a hitter's day in words, many ways (r: a box row; doubles, triples and steals when the game's box has them)"""
    k, ab, runs, h, rbi, hr, bb, so = r[:8]
    d2, d3, sb = (r[8], r[9], r[10]) if len(r) > 10 else (0, 0, 0)
    n = x.name(k)
    num = N._num
    pk = lambda tag, *o: o[zlib.crc32(f"{sd}{k}{tag}".encode()) % len(o)]
    rbis = f"{num(rbi)} RBI" if rbi > 1 else "an RBI"
    solo = rbi == 1 and hr == 1 and h == 1
    homer = (pk("h", "a home run", "a homer", "a solo shot") if solo else pk("h", "a home run", "a homer", "a home run"))
    extra = []  # (the extra-base hits)
    if d2:
        extra.append("a double" if d2 == 1 else f"{num(d2)} doubles")
    if d3:
        extra.append("a triple" if d3 == 1 else f"{num(d3)} triples")
    if hr:
        extra.append(homer if hr == 1 else f"{num(hr)} home runs")
    with_ = list(extra)
    if rbi and not (hr == 1 and solo and "solo" in homer):
        with_.append(rbis)
    if sb and len(with_) < 3:
        with_.append("a stolen base" if sb == 1 else f"{num(sb)} stolen bases")
    line = f"{h}-for-{ab}"
    scored = "" if runs < 2 else pk("r", " and scored twice", " and crossed the plate twice") if runs == 2 else \
        f" and scored {num(runs)} times"
    drove = (f" and drove in {num(rbi)}" if rbi >= 2 else "")
    opts = [f"{n} went {line}" + (f" with {listed(with_)}" if with_ else "") +
            ((("," + scored) if len(with_) == 2 and scored else scored) if len(with_) < 3 else "")]
    if h >= 2 and with_:
        opts.append(f"{n} was {line}" + f" with {listed(with_)}")
    if hr >= 2:
        twice = "twice" if hr == 2 else f"{num(hr)} times"
        more = rbi > hr
        opts += [f"{n} homered {twice}" + (f" and drove in {num(rbi)}" if more else ""),
                 f"{n} went deep {twice}" + (f", finishing with {rbis}" if more else ""),
                 f"{n} hit {num(hr)} home runs" + (f" and drove in {num(rbi)}" if more else ""),
                 f"{n} had {'a two' if hr == 2 else 'a three' if hr == 3 else 'a ' + num(hr)}-homer game" +
                 (f" with {rbis}" if more else ""),
                 f"{n} cleared the fences {twice}" + (f", driving in {num(rbi)}" if more else "")]
        if h == hr:
            ps_ = n + ("'" if n.endswith("s") else "'s")
            opts.append(f"{ps_} {num(h)} hits were all home runs" if h > 2 else f"{ps_} two hits were both home runs")
    elif hr == 1:
        opts += [(f"{n} homered, drove in {num(rbi)} and finished with {num(h)} hits" if drove else
                  f"{n} homered and finished with {num(h)} hits") if h >= 3 else f"{n} homered" + drove,
                 (f"{n} hit {homer}, one of his {num(h)} hits," + drove if drove else
                  f"{n} hit {homer}, one of his {num(h)} hits") if h >= 2 else f"{n} hit {homer}" + drove,
                 f"{n} went deep" + (f" and drove in {num(rbi)}" if rbi >= 2 else "") +
                 (f" in a {num(h)}-hit game" if h >= 3 else ""),
                 f"{n} connected for {homer}" + drove]
        if rbi >= 3:
            opts.append(f"{n}{chr(39) if n.endswith('s') else chr(39) + 's'} three-run homer was the big blow"
                        if rbi == 3 and h == 1 else f"{n} homered as part of a {num(h)}-hit day and drove in {num(rbi)}"
                        if h >= 2 else f"{n} homered and drove in {num(rbi)}")
    if h >= 3 and hr < 2:
        inc = f", including {listed(extra)}" if extra else ""
        opts += [f"{n} had {num(h)} hits{inc}" + ((", and" if inc else " and") + f" drove in {num(rbi)}" if rbi >= 2 else ""),
                 f"{n} collected {num(h)} hits" + (f" and drove in {num(rbi)}" if rbi >= 2 else
                                                   " and an RBI" if rbi == 1 else ""),
                 (f"{n} was a perfect {line}" if h == ab else f"{n} had a {num(h)}-hit day") + (
                     f" with {rbis}" if rbi else ""),
                 f"{n} had a {num(h)}-hit game" + (f" and {rbis}" if rbi else "")]
        if h >= 4:
            opts.append(f"{n} banged out {num(h)} hits" + (f" and drove in {num(rbi)}" if rbi >= 2 else ""))
        if h + bb >= 4 and bb:
            opts.append(f"{n} reached base {num(h + bb)} times" + (f" and drove in {num(rbi)}" if rbi >= 2 else ""))
    elif rbi >= 3 and not hr:
        opts += [f"{n} drove in {num(rbi)}" + (f" with {listed(extra)}" if extra else ""),
                 f"{n} knocked in {num(rbi)} runs", f"{n} drove in {num(rbi)} runs" + (
                     f" on {num(h)} hits" if h >= 2 else ""),
                 f"{n} had {num(rbi)} RBI" + (f" on {num(h)} hit{'s' if h != 1 else ''}" if h else "")]
    elif h == 2 and not hr:
        among = extra and len(extra) == 1
        opts += [f"{n} had two hits" + (f", {listed(extra)} among them" if among else "") + (
                     (f", and {rbis}" if among else f" and {rbis}") if rbi else ""),
                 f"{n} had a two-hit game" + (f" with {rbis}" if rbi else ""),
                 f"{n} had a pair of hits" + (f" and {rbis}" if rbi else "")]
        if second:
            opts += [f"{n} added two hits" + (f" and {rbis}" if rbi else ""),
                     f"{n} chipped in two hits" + (f" and {rbis}" if rbi else "")]
        if d2 == 2:
            opts.append(f"{n} doubled twice" + (f" and drove in {num(rbi)}" if rbi >= 2 else ""))
    elif rbi == 2 and not hr:
        opts += [f"{n} drove in two", f"{n} knocked in a pair of runs"]
    return pk("b", *opts)


def gem_context(x, g, k, r, opp, seed, mine=None, box=None):
    """A starter's day against the season around it: how good the lineup he faced has been (its runs a game, its
    rank, how often it's been held down or broken out), his own starts before (his longest outing or first scoreless
    one, a bounce-back, the most runs he's allowed, a rare bad night for a good pitcher), and a hard-luck loss. For
    a strong start or a rough one; one sentence (no period), or "" (mine: his club; box: every box score)"""
    outs, runs, er = r[1], r[3], r[4]
    allowed = runs if runs is not None else er
    if x.post:  # (only October's games on the schedule then)
        return ""
    if allowed is None:
        return ""
    good = (outs >= 21 and allowed <= 1) or (outs >= 18 and allowed <= 2) or (outs >= 15 and allowed == 0)
    bad = allowed >= 6 or (allowed >= 5 and outs <= 12)
    if not good and not bad:
        return ""
    games = [q for q in x.save.get("games") or [] if q.get("played") and q["day"] < g["day"]]
    before = [q for q in games if opp in (q["home"], q["away"])]
    if len(before) < 8:
        return ""
    scored = [q["hr"] if q["home"] == opp else q["ar"] for q in before]
    avg = sum(scored) / len(scored)
    per = collections.defaultdict(list)
    for q in games:
        per[q["home"]].append(q["hr"])
        per[q["away"]].append(q["ar"])
    order = sorted(per, key=lambda t: -sum(per[t]) / max(1, len(per[t])))
    rk = order.index(opp) + 1 if opp in order else None
    n_cl = len(order)
    O, nm = x.club(opp), x.last(k)
    words = {1: "the best", 2: "the second-best", 3: "the third-best"}
    low = {0: "the worst", 1: "the second-worst", 2: "the third-worst"}
    sd = f"{seed}{k}gx"
    pk = lambda tag, *o: pick(sd + tag, *o)
    # (his own starts before this one, in the box scores)
    prior = []
    for key_, bx in sorted((box or {}).items()):
        if key_[0] >= g["day"] or N.day(key_[0]).year != N.day(g["day"]).year:
            continue
        for t_, rows in bx["pit"].items():
            if rows and rows[0][0] == k:
                q = rows[0]
                prior.append((key_[0], q[1], q[3] if q[3] is not None else q[4], q[4],
                              key_[1] if key_[2] == t_ else key_[2]))
    in_game = g["hr"] if g["home"] == opp else g["ar"]
    my_runs = (g["hr"] if g["home"] == mine else g["ar"]) if mine is not None else None
    if good:
        if outs >= 21 and allowed <= 1:
            if rk and rk <= 3:
                return pk("a", f"The {O} came in with {words[rk]} offense in baseball, scoring {avg:.1f} runs a game",
                          f"That was against {words[rk]} lineup in the majors: the {O} had been averaging {avg:.1f} "
                          "runs a game",
                          f"Few have done that to the {O}, who came in scoring {avg:.1f} runs a game, "
                          f"{words[rk].replace('the ', '')} in baseball",
                          f"The {O} came in scoring {avg:.1f} runs a game, {words[rk].replace('the ', '')} in baseball",
                          f"It came against {words[rk]} offense in the majors, the {O} ({avg:.1f} runs a game)",
                          f"The {O} lineup, {words[rk].replace('the ', '')} in the majors at {avg:.1f} runs a game, had no answer")
            held = sum(1 for v in scored if v <= 1)
            if held == 0:
                return pk("b", f"No one had held the {O} to a run or less all season",
                          f"It was the first time all season the {O} were held to one run or fewer",
                          f"The {O} hadn't been held to a run in any of their first {len(before)} games",
                          f"The {O} hadn't been held to one run or fewer until now",
                          f"Nobody had done that to the {O} all season",
                          f"It was a first for the {O} this season: one run or fewer")
            if held <= 2 and avg >= 4.8:
                return pk("c", f"The {O}, who came in averaging {avg:.1f} runs a game, had been held to a run or less "
                               f"only {N._num(held)} time{'s' if held > 1 else ''} before",
                          f"It doesn't happen often to the {O}: they'd scored a run or less just {N._num(held)} "
                          f"time{'s' if held > 1 else ''} all season",
                          f"The {O} ({avg:.1f} runs a game) don't get held down like that often: {N._num(held)} time{'s' if held > 1 else ''} before this",
                          f"Only {N._num(held)} time{'s' if held > 1 else ''} before had the {O} been held to a run or less",
                          f"It was a rare off night for the {O}, who had scored a run or less only {N._num(held)} time{'s' if held > 1 else ''}",
                          f"The {O}, at {avg:.1f} runs a game, had managed a run or less only {N._num(held)} time{'s' if held > 1 else ''} before")
        if mine is not None and my_runs is not None and my_runs <= 1 and g["day"] and \
                ((g["hr"] < g["ar"]) if g["home"] == mine else (g["ar"] < g["hr"])):
            return pk("h", f"He deserved better: the {x.club(mine)} scored {runs_word(my_runs) if my_runs else 'nothing'} "
                           "for him",
                      f"A hard-luck loss; the {x.club(mine)} gave him {runs_word(my_runs) if my_runs else 'no runs'} to "
                      "work with",
                      f"The {x.club(mine)} just didn't hit for him",
                      f"He got no help from the {x.club(mine)} offense",
                      f"The {x.club(mine)} left him on his own, with {runs_word(my_runs) if my_runs else 'no runs'} of support",
                      f"He pitched well enough to win; the {x.club(mine)} bats didn't")
        if rk and rk <= 5:
            return pk("d", f"The {O} came in {inning(rk)} in baseball in scoring",
                      f"That's no easy lineup: the {O} had been scoring {avg:.1f} runs a game",
                      f"He did it against one of the league's best offenses, the {O} ({avg:.1f} runs a game)",
                      f"It came against the {O}, {inning(rk)} in baseball in runs",
                      f"The {O} can hit: {avg:.1f} runs a game coming in",
                      f"The {O} had been one of the best-hitting clubs around ({avg:.1f} runs a game)")
        if len(prior) >= 3:
            if outs >= 27 and max(p_[1] for p_ in prior) < 27:
                return pk("n", "It was his first complete game of the season", "He hadn't gone the distance all "
                          "season", "It was the first time all year he finished what he started",
                          "He hadn't finished a game all year until this one", "It was his first nine-inning start of the year",
                          "Until this one, he'd never gone the distance this year")
            if outs > max(p_[1] for p_ in prior):
                return pk("e", "It was his longest outing of the season", "He hadn't gone that deep all season",
                          "No start of his this season had lasted longer",
                          "He'd never pitched deeper into a game this season", "It was the deepest he'd gone all season",
                          "He went further than in any start this season")
            if allowed == 0 and all(p_[2] for p_ in prior):
                return pk("f", "It was his first scoreless start of the year", "He hadn't thrown a scoreless start "
                          "until now",
                          "It was the first time this season he didn't allow a run", "He hadn't kept a club scoreless in a start all year",
                          "Every start before this one, he'd allowed at least a run", "He'd given up a run in every start before this one")
            last_ = prior[-1]
            if last_[2] >= 5:
                return pk("g", f"A bounce-back: the {x.club(last_[4])} had hit him for {runs_word(last_[2])} last time out",
                          f"Last time out, the {x.club(last_[4])} scored {runs_word(last_[2])} off him. Not this time",
                          f"It made up for his last start, when the {x.club(last_[4])} got to him for "
                          f"{runs_word(last_[2])}",
                          f"He bounced back nicely from a rough start against the {x.club(last_[4])} ({runs_word(last_[2])})",
                          f"A much better outing than his last, when the {x.club(last_[4])} scored {runs_word(last_[2])}",
                          f"After giving up {runs_word(last_[2])} to the {x.club(last_[4])} last time, he answered")
        return ""
    # (a rough day)
    if rk and n_cl - rk <= 2:
        return pk("i", f"And the {O} came in with {low[n_cl - rk]} offense in baseball, at {avg:.1f} runs a game",
                  f"That was against a lineup scoring {avg:.1f} runs a game, {low[n_cl - rk].replace('the ', '')} in "
                  "the majors",
                  f"The {O} don't usually do that: they came in averaging {avg:.1f} runs a game",
                  f"It was an unlikely lineup to do it: the {O} average {avg:.1f} runs a game",
                  f"The {O} ({avg:.1f} runs a game) don't usually hit like that",
                  f"That's a lot from the {O}, who came in scoring {avg:.1f} a game")
    if in_game > max(scored):
        return pk("j", f"It was the most runs the {O} had scored in a game all season",
                  f"The {O} hadn't scored that many all season", f"It was a season high for the {O}", f"The {O} had their best game at the plate this year",
                  f"It was the {O}' biggest game at the plate this season",
                  f"The {O} put up a season high against him")
    if len(prior) >= 3:
        if allowed > max(p_[2] for p_ in prior):
            return pk("k", "It was the most runs he's allowed in a start this season",
                      "No one had hit him that hard all season", "It was his worst start of the season", "He'd never been hit harder this season", "It was a start to forget",
                      "It was the roughest outing of his season")
        o_ = sum(p_[1] for p_ in prior)
        e_ = sum(p_[3] or 0 for p_ in prior)
        if o_ >= 90 and 27 * e_ / o_ <= 3.2:
            return pk("l", f"It was a rare off night: he came in with {an(f'{27 * e_ / o_:.2f}')} {27 * e_ / o_:.2f} ERA",
                      f"That's not like him; his ERA had been {27 * e_ / o_:.2f}",
                      f"An off night for a pitcher who'd had {an(f'{27 * e_ / o_:.2f}')} {27 * e_ / o_:.2f} ERA",
                      f"It was out of character for a pitcher with {an(f'{27 * e_ / o_:.2f}')} {27 * e_ / o_:.2f} ERA",
                      f"It doesn't happen often to him ({27 * e_ / o_:.2f} ERA coming in)",
                      f"It was one bad day for a pitcher who came in with {an(f'{27 * e_ / o_:.2f}')} {27 * e_ / o_:.2f} ERA")
    if avg <= 4.0:
        return pk("m", f"The {O} had been averaging only {avg:.1f} runs a game",
                  f"That from a lineup that had been scoring {avg:.1f} runs a game",
                  f"It came against a weak offense, too ({avg:.1f} runs a game)", f"The {O} aren't much of an offense ({avg:.1f} runs a game)",
                  f"That's surprising from a lineup averaging {avg:.1f} runs", f"The {O} had been scoring just {avg:.1f} runs a game")
    return ""


def pit_words(x, r, sd="", opp=None):
    """ "Zack Greinke allowed one run on four hits over seven innings, striking out eight", and other ways to say a
    pitcher's day: a gem, scoreless innings, a complete game or shutout, a short or rough outing (opp: the club he
    faced, for "held the Tigers to ...")"""
    k, outs, h, runs, er, bb, so = r[:7]
    inn = lambda o: N._num(o // 3) if o % 3 == 0 else ip(o)  # ("five innings", "5 2/3 innings")
    ins = f"{inn(outs)} inning{'s' if outs != 3 else ''}"
    n, num = x.name(k), N._num
    them = f"the {x.club(opp)}" if opp else "them"
    pk = lambda *o: o[zlib.crc32(f"{sd}{k}p".encode()) % len(o)]
    pk2 = lambda *o: o[zlib.crc32(f"{sd}{k}q".encode()) % len(o)]
    ks = "" if so < 5 else pk2(f", striking out {num(so)}", f", with {num(so)} strikeouts", f", fanning {num(so)}",
                                f", striking out {num(so)}",
                                f" and struck out {num(so)}", f", with {num(so)} strikeouts mixed in")
    if bb >= 5:
        ks = (f", striking out {num(so)} and walking {num(bb)}" if so >= 5 else
              pk2(f", walking {num(bb)}", f" while walking {num(bb)}"))
    into = f"the {inning(outs // 3 + 1)}" if outs % 3 and outs // 3 < 9 else None  # ("pitched into the seventh")
    if h is None or runs is None:  # (a box from the saves: earned runs only)
        ers = "no earned runs" if not er else "an earned run" if er == 1 else f"{num(er)} earned runs"
        if outs >= 27 and not er:
            return pk(f"{n} went the distance without allowing an earned run", f"{n} threw a complete game "
                      "without an earned run") + (f", striking out {num(so)}" if so >= 5 else "")
        if outs >= 27:
            return pk(f"{n} went the distance, allowing {ers}", f"{n} threw a complete game, charged with {ers}") + \
                ks.replace(" and struck out", ", striking out")
        if not er and outs >= 15:
            return pk(f"{n} didn't allow an earned run in {ins}", f"{n} held {them} without an earned run for {ins}",
                      f"{n} worked {ins} without an earned run", f"{n} allowed no earned runs over {ins}",
                      f"{n} kept {them} from an earned run for {ins}", f"{n} didn't give up an earned run over {ins}") + ks
        if er >= 5 and outs < 18:
            return pk(f"{n} was charged with {ers} in {ins}", f"{n} was roughed up for {ers} in {ins}",
                      f"{n} gave up {ers} in only {ins}", f"{n} lasted {ins}, giving up {ers}", f"{n} allowed {ers} before leaving after {ins}",
                      f"{them[0].upper() + them[1:]} tagged {n} for {ers} in {ins}")
        ks_ers = ks.replace(" and struck out", ", striking out")  # (after "allowing ...", never "and struck out")
        return pk(f"{n} allowed {ers} over {ins}", f"{n} gave up {ers} in {ins}",
                  f"{n} worked {ins}, allowing {ers}", f"{n} lasted {ins}, giving up {ers}", f"{n} was charged with {ers} in {ins}",
                  f"{n} allowed {ers} in {ins} of work") + ks_ers
    rs = "no runs" if not runs else runs_word(runs)
    hs = "no hits" if not h else "one hit" if h == 1 else f"{num(h)} hits"
    if outs >= 27 and not runs:
        return pk(f"{n} threw a {hs.replace('one hit', 'one-hit').replace(' hits', '-hit')} shutout"
                  if h and h <= 4 else f"{n} threw a shutout, scattering {hs}",
                  f"{n} went the distance, blanking {them} on {hs}",
                  f"{n} shut out {them} on {hs}", f"{n} pitched a complete-game shutout, allowing {hs}", f"{n} blanked {them} on {hs}, going all nine") + \
            ks.replace(" and struck out", ", striking out")
    if outs >= 27:
        return pk(f"{n} went the distance, allowing {rs} on {hs}", f"{n} threw a complete game, giving up {rs} on "
                  f"{hs}", f"{n} pitched all nine innings, allowing {rs} on {hs}", f"{n} finished what he started, allowing {rs} on {hs}",
                  f"{n} went all the way, giving up {rs} on {hs}", f"{n} needed no help, allowing {rs} on {hs} in a complete game") + \
            ks.replace(" and struck out", ", striking out")
    if not runs and outs >= 12:
        return pk(f"{n} threw {ins} of scoreless ball", f"{n} blanked {them} over {ins}",
                  f"{n} kept {them} off the board for {ins}",
                  f"{n} scattered {hs} over {ins} without allowing a run" if h else
                  f"{n} held {them} hitless for {ins}",
                  f"{n} held {them} scoreless for {ins}", f"{n} put up zeros for {ins}") + ks
    if runs >= 5 and outs < 18:
        o = [f"{n} was hit hard, allowing {rs} on {hs} in {ins}", f"{n} gave up {rs} on {hs} in "
             f"only {ins}", f"{n} was roughed up for {rs} on {hs} in {ins}",
             f"{n} struggled, giving up {rs} on {hs} in {ins}"]
        if into:
            o.append(f"{n} was knocked out in {into}, charged with {rs} on {hs}")
        return pk(*o)
    if outs < 12:
        o = [f"{n} lasted only {ins}, allowing {rs} on {hs}" if runs else
             f"{n} was lifted after {ins} without allowing a run",
             f"{n} was gone after {ins}, charged with {rs}" if runs else f"{n} threw {ins} of scoreless relief"
             if outs <= 6 else f"{n} left after {ins} without allowing a run"]
        if into and runs:
            o.append(f"{n} didn't make it out of {into}, allowing {rs} on {hs}")
        return pk(*o)
    if outs >= 21 and runs <= 1:
        o = [f"{n} allowed {rs} on {hs} over {ins}", f"{n} held {them} to {rs} on {hs} over {ins}",
             f"{n} was sharp, allowing {rs} on {hs} in {ins}", f"{n} dominated {them}, allowing {rs} on {hs} over {ins}",
             f"{n} gave up {rs} on {hs} in {ins}"]
        if into:
            o.append(f"{n} pitched into {into}, allowing {rs} on {hs}")
        return pk(*o) + ks.replace(" and struck out", ", striking out")
    if outs >= 18 and runs <= 3:
        o = [f"{n} allowed {rs} on {hs} over {ins}", f"{n} gave up {rs} on {hs} in {ins}",
             f"{n} turned in a quality start, allowing {rs} on {hs} in {ins}",
             f"{n} held {them} to {rs} on {hs} over {ins}"]
        if into:
            o.append(f"{n} pitched into {into}, allowing {rs} on {hs}")
        return pk(*o) + ks.replace(" and struck out", ", striking out")
    out_ = pk(f"{n} allowed {rs} on {hs} over {ins}", f"{n} gave up {rs} on {hs} in {ins}",
              f"{n} worked {ins}, allowing {rs} on {hs}", f"{n} was touched for {rs} on {hs} in {ins}", f"{n} lasted {ins}, giving up {rs} on {hs}",
              f"{them[0].upper() + them[1:]} got {rs} on {hs} off {n} in {ins}")
    if ks.startswith(" and struck out") and re.search(r", \w+ing ", out_):  # ("allowing ..., striking out", not "and struck out")
        ks = f", striking out {num(so)}"
    if ks and out_.startswith(them[0].upper() + them[1:]):  # (the other club's the subject: whose strikeouts?)
        return out_
    return out_ + ks


def rare_lines(x, box, win, lose, seed):
    """The rare things a box score shows, said first in a game story: a no-hitter or perfect game (one pitcher or
    several), a cycle, four home runs, six hits, a pitcher's home run, a position player on the mound, four steals.
    ([sentences], {players they cover}, {pitchers whose own line they replace})"""
    out, who_, pit_done = [], set(), set()
    num = N._num
    bw, bl = box["bat"].get(win, []), box["bat"].get(lose, [])
    pw = box["pit"].get(win, [])
    nm = x.name
    pk = lambda tag, *o: o[zlib.crc32(f"{seed}{tag}".encode()) % len(o)]
    O = x.club(lose)
    if bl and pw and not sum(r[3] for r in bl) and sum(r[1] for r in pw) >= 27:  # (no hits for the losers)
        ks = sum(r[6] for r in pw)
        bb = sum(r[5] for r in pw)
        extra = [f"walking {num(bb)}" if bb else "", f"striking out {num(ks)}" if ks else ""]
        extra = " and ".join(e for e in extra if e)
        if len(pw) == 1:
            k, outs = pw[0][0], pw[0][1]
            if not bb and sum(r[1] for r in bl) == outs:  # (every at-bat an out: no one reached)
                out.append(pk("pg", f"{nm(k)} threw a perfect game, retiring all {outs} {O} he faced" +
                              (f" and striking out {num(ks)}." if ks else "."),
                              f"{nm(k)} was perfect: {outs} up, {outs} down" + (f", with {num(ks)} strikeouts." if ks
                                                                               else "."),
                              f"Not one {x.club(lose)[:-1] if x.club(lose).endswith('s') else x.club(lose) + ' hitter'} reached "
                              f"base against {nm(k)}, who threw a perfect game" +
                              (f" and struck out {num(ks)}." if ks else "."),
                              f"{nm(k)} retired every {O.replace('the ', '')} hitter he faced, {outs} in a row" + (f", striking out {num(ks)}." if ks else "."),
                              f"Perfection: {nm(k)} allowed no one on base" + (f" and struck out {num(ks)}." if ks else "."),
                              f"{nm(k)} threw the rarest of games, a perfect one" + (f", with {num(ks)} strikeouts." if ks else ".")))
            else:
                out.append(pk("nh", f"{nm(k)} no-hit the {O}" + (f", {extra}." if extra else "."),
                              f"{nm(k)} threw a no-hitter" + (f", {extra}." if extra else "."),
                              f"The {O} never got a hit off {nm(k)}" + (
                                  ", who " + extra.replace("walking", "walked").replace("striking out", "struck out") + "."
                                  if extra else "."),
                              f"{nm(k)} held the {O} without a hit" + (f", {extra}." if extra else "."),
                              f"No hits for the {O}: {nm(k)} threw a no-hitter" + (f", {extra}." if extra else "."),
                              f"{nm(k)} pitched a no-hitter against the {O}" + (f", {extra}." if extra else ".")))
            pit_done.add(k)
        else:
            names = listed([nm(r[0]) for r in pw])
            out.append(pk("cn", f"{names} combined on a no-hitter.", f"{names} combined to no-hit the {O}.",
                          f"It took {num(len(pw))} pitchers, {names}, but the {O} never got a hit.",
                          f"{names} teamed up on a no-hitter.", f"Combined no-hitter: {names}.",
                          f"The {O} were held hitless by {names}."))
            pit_done.update(r[0] for r in pw)
        who_ |= pit_done
    for t, rows in ((win, bw), (lose, bl)):
        C = x.club(t)
        for r in rows:
            k, ab, runs, h, rbi, hr = r[:6]
            d2, d3, sb = (r[8], r[9], r[10]) if len(r) > 10 else (0, 0, 0)
            n = nm(k)
            if len(r) > 10 and hr and d2 and d3 and h - d2 - d3 - hr >= 1:
                out.append(pk(f"cy{k}", f"{n} hit for the cycle, going {h}-for-{ab}" + (
                    f" with {num(rbi)} RBI." if rbi > 1 else "."),
                    f"{n} completed the cycle: a single, a double, a triple and a home run" +
                    (f", {num(rbi)} RBI in all." if rbi > 1 else "."),
                    f"{n} hit for the cycle, about as rare a day as a hitter can have.",
                    f"{n} had the rarest of days: a cycle" + (f", with {num(rbi)} RBI." if rbi > 1 else "."),
                    f"Single, double, triple, homer: {n} hit for the cycle.", f"{n} cycled, going {h}-for-{ab}."))
                who_.add(k)
            elif hr >= 4:
                out.append(pk(f"h4{k}", f"{n} hit {num(hr)} home runs, something only a handful of players have "
                              "ever done.", f"{n} homered {num(hr)} times, a feat few hitters in history have managed.",
                              f"{num(hr).capitalize()} homers for {n}, a feat almost no one has done.",
                              f"{n} went deep {num(hr)} times, one of the rarest days a hitter can have.",
                              f"{n} homered {num(hr)} times in one game.", f"A {num(hr)}-homer game for {n}, a near-historic day."))
                who_.add(k)
            elif h >= 6:
                out.append(pk(f"h6{k}", f"{n} had {num(h)} hits.", f"{n} went {h}-for-{ab}, as many hits as a "
                              "player gets in a game.", f"{num(h).capitalize()} hits for {n}.", f"{n} piled up {num(h)} hits.",
                              f"{n} had a {num(h)}-hit day.", f"{n} collected {num(h)} hits in {ab} at-bats."))
                who_.add(k)
            if hr and x.db.pos(k) in ("RHP", "LHP"):
                out.append(pk(f"ph{k}", f"{n} helped himself with {'a home run' if hr == 1 else num(hr) + ' home runs'}.",
                              f"Even the pitcher got in on it: {n} homered.", f"{n}, the pitcher, went deep.", f"{n} homered from the pitcher's spot.", f"The pitcher, {n}, went yard."
                              ) if t == win else f"{n}, pitching for the {C}, even homered.")
                who_.add(k)
            if sb >= 4:
                out.append(pk(f"sb{k}", f"{n} stole {num(sb)} bases.", f"{n} ran wild, stealing {num(sb)} bases.", f"{n} swiped {num(sb)} bases.", f"{num(sb).capitalize()} steals for {n}.",
                              f"{n} was a menace on the bases, stealing {num(sb)}.", f"{n} stole {num(sb)} times."))
    margin = abs(sum(r[2] for r in bw) - sum(r[2] for r in bl))
    for t in (win, lose):
        for r in box["pit"].get(t, []):
            k, outs = r[0], r[1]
            if x.db.pos(k) not in ("", "RHP", "LHP"):
                pos = POS_WORD.get(x.db.pos(k), "position player")
                ins = ((N._num(outs // 3) if not outs % 3 else ip(outs)) + f" inning{'s' if outs != 3 else ''}"
                       if outs else "a batter")
                out.append(pk(f"pp{k}", f"With the game out of hand, the {x.club(t)} sent {pos} {nm(k)} to the "
                              f"mound for {ins}.", f"The {x.club(t)} used {pos} {nm(k)} on the mound for {ins}.",
                              f"{pos[0].upper() + pos[1:]} {nm(k)} pitched {ins} in mop-up duty for the {x.club(t)}.",
                              f"The {x.club(t)} saved their bullpen by sending {pos} {nm(k)} out for {ins}.",
                              f"Position player pitching: {nm(k)} ({pos}) worked {ins}.", f"{nm(k)}, normally {an(pos)} {pos}, took the mound for {ins}.")
                           if margin >= 6 else f"The {x.club(t)} turned to {pos} {nm(k)} on the mound for {ins}.")
                pit_done.add(k)
    return out, who_, pit_done


PLAY_WORDS = {"hr": "homer", "3b": "triple", "2b": "double", "1b": "single", "bb": "walk", "sf": "sacrifice fly",
              "out": "groundout"}


def play_words(m):
    """ "two-run homer", "grand slam", "RBI single", "bases-loaded walk" """
    w, rbi = m.get("what"), m.get("rbi") or 0
    if w == "hr":
        return "grand slam" if rbi == 4 else "solo homer" if rbi <= 1 else f"{N._num(rbi)}-run homer"
    if w == "bb":
        return "bases-loaded walk"
    if w == "sf":
        return "sacrifice fly"
    if w in PLAY_WORDS:
        # (a hit drives in three at most; more means an error on the play too: no "four-run single")
        return (f"bases-clearing {PLAY_WORDS[w]}" if rbi > 3 else f"{N._num(rbi)}-run {PLAY_WORDS[w]}" if rbi > 1
                else f"RBI {PLAY_WORDS[w]}")
    return ""


def key_plays(x, box, g, win, lose):
    """From the scoring plays the Launcher saw (box["moments"]): the walk-off, the hit that put the winners ahead for
    good (sixth inning on), a grand slam. [dict(kind, m, words)], the biggest first; [] without the plays"""
    ms = [m for m in box.get("moments") or [] if m.get("batter")]
    if not ms or g is None:
        return []
    out = []
    home_won = win == g["home"]
    margin = lambda sc, t: (sc[0] - sc[1]) if t == g["home"] else (sc[1] - sc[0])
    last = ms[-1]
    walk = (home_won and last["team"] == win and last["inn"] >= 8 and margin(last["after"], win) > 0 >=
            margin(last["before"], win) and last["after"][0] == g["hr"] and last["after"][1] == g["ar"])
    if walk:
        out.append(dict(kind="walkoff", m=last, words=play_words(last)))
    else:
        flips = [m for m in ms if m["team"] == win and margin(m["after"], win) > 0 >= margin(m["before"], win)]
        later = ms[ms.index(flips[-1]) + 1:] if flips else []
        if flips and flips[-1]["inn"] >= 5 and all(margin(m["after"], win) > 0 for m in later):
            out.append(dict(kind="ahead", m=flips[-1], words=play_words(flips[-1])))
    for m in ms:
        if m.get("what") == "hr" and m.get("rbi") == 4 and not any(o["m"] is m for o in out):
            out.append(dict(kind="slam", m=m, words="grand slam"))
    return out


def play_lines(x, box, g, win, lose, seed):
    """The key plays in words: "Juan Uribe's two-run homer in the bottom of the ninth won it." [sentences], players"""
    out, who_ = [], set()
    pk = lambda tag, *o: o[zlib.crc32(f"{seed}{tag}".encode()) % len(o)]
    for kp in key_plays(x, box, g, win, lose):
        m, w = kp["m"], kp["words"]
        n, C = x.name(m["batter"]), x.club(m["team"])
        half = ("bottom" if m["side"] == 0 else "top") + f" of the {inning(m['inn'] + 1)}"
        down = -((m["before"][0] - m["before"][1]) if m["team"] == g["home"] else (m["before"][1] - m["before"][0]))
        if kp["kind"] == "walkoff":
            o = ([f"{n}'s walk-off {w} in the {half} won it.", f"{n} ended it with {an(w)} {w} in the {half}.",
                  f"{n} won it with {an(w)} {w} in the {half}."] if w else
                 [f"{n} drove in the winning run in the {half}."])
            if w and m["what"] == "hr":
                o.append(f"{n} sent everyone home with {an(w)} {w} in the {half}.")
            if down > 0 and w:
                o.append(f"Down {N._num(down)} in the {half}, the {C} won it on {n}'s {w}.")
            out.append(pk("wo", *o))
        elif kp["kind"] == "ahead":
            inn = inning(m["inn"] + 1)
            o = ([f"{n}'s {w} in the {inn} put the {C} ahead for good.",
                  f"{n} gave the {C} the lead for good with {an(w)} {w} in the {inn}.",
                  f"The go-ahead run came on {n}'s {w} in the {inn}."] if w else
                 [f"{n} drove in the go-ahead run in the {inn}."])
            out.append(pk("ga", *o))
        else:
            out.append(pk(f"gs{m['batter']}", f"{n} hit a grand slam in the {inning(m['inn'] + 1)}.",
                          f"{n} cleared the bases with a grand slam in the {inning(m['inn'] + 1)}.",
                          f"{n} unloaded the bases with a slam in the {inning(m['inn'] + 1)}.",
                          f"A grand slam by {n} in the {inning(m['inn'] + 1)} did the damage.",
                          f"{n} launched a grand slam in the {inning(m['inn'] + 1)}.",
                          f"The big blow: {n}'s grand slam in the {inning(m['inn'] + 1)}."))
        who_.add(m["batter"])
    return out, who_


def pen_lines(x, box, g, win, lose, seed):
    """What the pitchers' order and the line score say together (the game's box: runs allowed by each pitcher):
    a starter who left with a lead the bullpen gave away, a reliever who couldn't hold one, a bullpen that didn't
    allow a run; and the errors behind unearned runs. [sentences]"""
    out = []
    num = N._num
    pk = lambda tag, *o: o[zlib.crc32(f"{seed}{tag}".encode()) % len(o)]
    if g is None or box.get("source") != "game":
        return out
    hl, al = list(g.get("hline") or []), list(g.get("aline") or [])
    if not hl or not al:
        return out
    lead_words = lambda n: f"{an(num(n))} {num(n)}-run lead"
    for t in (win, lose):
        rows = box["pit"].get(t, [])
        if not rows or any(r[3] is None for r in rows):
            continue
        pen_ = (box.get("pen") or {}).get(t)
        if pen_ and len(pen_) == len(rows) and [p_[0] for p_ in pen_] == [r[0] for r in rows]:
            # (the game's record of each change: the inning, and the lead when he left; exact, mid-inning too)
            final = (g["hr"] - g["ar"]) if t == g["home"] else (g["ar"] - g["hr"])
            told = False
            for j in range(1, len(pen_)):
                k, came, left, _ = pen_[j]
                lead_in = pen_[j - 1][3]
                lead_out = pen_[j][3] if left else final
                if lead_in > 0 and lead_out <= 0 and not told:
                    nm, inn = x.name(k), inning(came + 1)
                    save_sit = came >= 6 and lead_in <= 3
                    lost = "tied" if lead_out == 0 else "behind"
                    o = [f"{nm} came on with {lead_words(lead_in)} in the {inn} and couldn't hold it.",
                         f"{nm} couldn't protect {lead_words(lead_in)} in the {inn}.",
                         f"The {x.club(t)} led by {num(lead_in)} when {nm} came on in the {inn}; he left with them "
                         f"{lost}." if left else f"The {x.club(t)} led by {num(lead_in)} when {nm} came on in the {inn}."]
                    if save_sit:
                        o += [f"{nm} blew the save in the {inn}, giving up {lead_words(lead_in)}.",
                              f"{nm} blew a save chance in the {inn}."]
                    s_ = pk(f"bl{k}", *o)
                    if pen_[0][3] > 0 and all(p_[3] > 0 for p_ in pen_[:j]):  # (the starter left it in front)
                        sn, lw = x.name(rows[0][0]), lead_words(pen_[0][3])
                        if j == 1:
                            s_ = pk(f"sl{k}", f"{sn} left with {lw}, but {nm} couldn't hold it in the {inn}.",
                                    f"{sn} handed the bullpen {lw}, and {nm} gave it up in the {inn}.",
                                    *([f"{sn} left with {lw}, but {nm} blew the save in the {inn}."] if save_sit
                                      else []),
                                    f"The {lw.split(' ', 1)[1]} {sn} left with didn't survive the {inn}: {nm} gave it up.",
                                    f"{nm} let {sn}'s {lw.split(' ', 1)[1]} slip away in the {inn}.")
                        else:
                            s_ = f"{sn} left with {lw}. " + s_
                    out.append(s_)
                    told = True
            pen = rows[1:]
            pouts = sum(r[1] for r in pen)
            if t == win and pen and pouts >= 6 and not any(r[3] for r in pen) and not told:
                names = listed([x.name(r[0]) for r in pen])
                ins = f"{num(pouts // 3) if not pouts % 3 else ip(pouts)} inning{'s' if pouts != 3 else ''}"
                out.append(pk("pen", f"The {x.club(t)} bullpen didn't allow a run over the last {ins}" +
                              (f": {names}." if len(pen) <= 3 else "."),
                              f"{names} combined for {ins} of scoreless relief." if len(pen) > 1 else
                              f"{names} finished with {ins} of scoreless relief.",
                              f"The {x.club(t)} bullpen threw up zeros for the last {ins}" + (f": {names}." if len(pen) <= 3 else "."),
                              f"The bullpen closed it out with {ins} of scoreless work" + (f" from {names}." if len(pen) <= 3 else "."),
                              f"No runs off the {x.club(t)} bullpen over the last {ins}" + (f" ({names})." if len(pen) <= 3 else "."),
                              f"The {x.club(t)} bullpen finished it, {ins} without a run" + (f": {names}." if len(pen) <= 3 else ".")))
            continue
        home = t == g["home"]
        mine, theirs = (hl, al) if home else (al, hl)
        c0, told = 0, False
        start_lead = None
        for j, r in enumerate(rows):
            k, outs, runs = r[0], r[1], r[3]
            c1 = c0 + outs
            e_, x_ = c0 // 3, c1 // 3
            clean = c0 % 3 == 0 and (c1 % 3 == 0 or j == len(rows) - 1) and sum(theirs[e_:x_ + (c1 % 3 > 0)]) == runs
            if clean and x_ > e_:
                own_in = sum(mine[:e_]) if home else sum(mine[:e_ + 1])
                opp_in = sum(theirs[:e_])
                own_out = sum(mine[:x_ - 1]) if home else sum(mine[:x_])
                opp_out = sum(theirs[:x_])
                if j == 0:
                    start_lead = (own_out, opp_out, x_) if own_out > opp_out else None
                elif own_in > opp_in and own_out <= opp_out and not told and e_ >= 5:
                    sc = f"{own_in}-{opp_in}"
                    nm = x.name(k)
                    lost = "tie" if own_out == opp_out else "lead"
                    s_ = pk(f"bl{k}", f"{nm} couldn't hold {an(sc)} {sc} lead in the {inning(e_ + 1)}.",
                            f"{nm} came on with {an(sc)} {sc} lead in the {inning(e_ + 1)} and gave it up.",
                            f"The {x.club(t)} led {sc} until {nm} came on in the {inning(e_ + 1)}.",
                            f"The {sc} lead was gone once {nm} pitched the {inning(e_ + 1)}.", f"{nm} gave back {an(sc)} {sc} lead in the {inning(e_ + 1)}.",
                            f"In the {inning(e_ + 1)}, {nm} let {an(sc)} {sc} lead get away.")
                    if start_lead and start_lead[2] <= e_:
                        sn = x.name(rows[0][0])
                        s_ = pk(f"sl{k}", f"{sn} left with {an(start_lead[0])} {start_lead[0]}-{start_lead[1]} lead, "
                                f"but {nm} couldn't hold it in the {inning(e_ + 1)}.",
                                f"{sn} handed the bullpen {an(start_lead[0])} {start_lead[0]}-{start_lead[1]} lead; "
                                f"{nm} gave it up in the {inning(e_ + 1)}.",
                                f"The bullpen couldn't protect {sn}'s {start_lead[0]}-{start_lead[1]} lead; {nm} gave it up in the {inning(e_ + 1)}.",
                                f"{sn} departed up {start_lead[0]}-{start_lead[1]}, and {nm} let it slip in the {inning(e_ + 1)}.",
                                f"{nm} couldn't hold the {start_lead[0]}-{start_lead[1]} lead {sn} left with; it was gone in the {inning(e_ + 1)}.",
                                f"{sn} turned over {an(start_lead[0])} {start_lead[0]}-{start_lead[1]} lead, but {nm} lost it in the {inning(e_ + 1)}.")
                    out.append(s_)
                    told = True
            c0 = c1
        pen = rows[1:]
        pouts = sum(r[1] for r in pen)
        if t == win and pen and pouts >= 6 and not any(r[3] for r in pen) and not told:
            names = listed([x.name(r[0]) for r in pen])
            ins = f"{num(pouts // 3) if not pouts % 3 else ip(pouts)} inning{'s' if pouts != 3 else ''}"
            out.append(pk("pen", f"The {x.club(t)} bullpen didn't allow a run over the last {ins}" +
                          (f": {names}." if len(pen) <= 3 else "."),
                          f"{names} combined for {ins} of scoreless relief." if len(pen) > 1 else
                          f"{names} finished with {ins} of scoreless relief.",
                          f"From there the bullpen took over, {ins} without a run" + (f" from {names}." if len(pen) <= 3
                                                                                       else "."),
                          f"The bullpen finished it off: {ins}, no runs" + (f" ({names})." if len(pen) <= 3 else "."),
                          f"{ins[0].upper() + ins[1:]} of shutout relief closed it out" + (f": {names}." if len(pen) <= 3 else ".")))
    for t in (lose, win):  # (errors, and the unearned runs they cost)
        errs = [(k, n) for k, n in (box.get("err") or {}).get(t, []) if n]
        if not errs:
            continue
        ue = sum((r[3] or 0) - (r[4] or 0) for r in box["pit"].get(t, []))
        ne = sum(n for _, n in errs)
        if not ue and ne < 2:
            continue
        who_ = (f"{POS_WORD.get(x.db.pos(errs[0][0]), '')} {x.name(errs[0][0])}".strip() if len(errs) == 1 else
                listed([x.name(k) for k, _ in errs]))
        made = f"{num(ne)} error{'s' if ne > 1 else ''}"
        by = (f", {'both' if ne == 2 else 'all'} by {who_}" if len(errs) == 1 and ne > 1 else
              f", by {who_}" if len(errs) == 1 else f" ({who_})")
        ues = "a run was unearned" if ue == 1 else f"{num(ue)} runs were unearned"
        uer = "an unearned run" if ue == 1 else f"{num(ue)} unearned runs"
        if ue:
            o = [f"The {x.club(t)} made {made}{by}, and {ues}.",
                 f"Sloppy defense cost the {x.club(t)}: {made} and {uer}."]
            if len(errs) == 1:
                o.append(f"{'An error' if ne == 1 else cap(made)} by {who_} led to {uer}.")
                o.append(f"{'An error' if ne == 1 else cap(made)} by {who_} cost the {x.club(t)} {uer}.")
            out.append(pk(f"e{t}", *o))
        else:
            out.append(pk(f"e{t}", f"The {x.club(t)} made {made}{by}.",
                          f"The {x.club(t)} were charged with {made}{by}.", f"The {x.club(t)} committed {made}{by}.",
                          f"Defense was a problem for the {x.club(t)}: {made}{by}.", f"The gloves let the {x.club(t)} down: {made}{by}.",
                          f"Sloppy defense hurt the {x.club(t)}: {made}{by}."))
    return out


def club_boxes(x, t, g):
    """A club's games this season before this one, newest first, with their box scores, as far back as the boxes go
    without a gap: [(game, box)], and whether they reach its first game of the season (so "first all season" holds)"""
    yr = N.day(g["day"]).year
    at = (g["day"], g.get("dh", 1))
    gs = sorted((q for q in x.save.get("games") or [] if q.get("played") and t in (q["home"], q["away"])
                 and N.day(q["day"]).year == yr and (q["day"], q.get("dh", 1)) < at),
                key=lambda q: (q["day"], q.get("dh", 1)), reverse=True)
    boxes = x.c.get("box") or {}
    out = []
    for q in gs:
        bx = boxes.get(N.game_key(q))
        if bx is None or t not in bx.get("pit", {}):
            return out, False
        out.append((q, bx))
    return out, True


def _ap_date(d):
    dt = N.day(d)
    return f"{N.AP_MONTHS[dt.month - 1]} {dt.day}"


def _hr_pitchers(bx, k, t):
    """Who gave up each of a hitter's homers in one game, from the scoring plays and the pitchers' innings (the
    game's box): [pitcher key or None (two pitchers in that inning: not known)], or None without the plays"""
    ms, pen = bx.get("moments"), bx.get("pen")
    if not ms or not pen:
        return None
    opp = next((o for o in pen if o != t), None)
    arms = pen.get(opp) or []
    out = []
    for m in ms:
        if m.get("batter") != k or m.get("what") != "hr":
            continue
        inn = m["inn"]
        who_ = [p[0] for j, p in enumerate(arms) if p[1] <= inn and (j == len(arms) - 1 or p[2] >= inn)]
        out.append(who_[0] if len(who_) == 1 else None)
    return out


def hit_context(x, g, r, t, opp, seed):
    """A big day at the plate against his season (the box scores of his club's games before it) and the staff he
    did it against: a first multi-homer game, a first homer in a while (or of the season), one off a left-hander, an
    0-for skid snapped, a season high in hits, the league's best pitching staff. One sentence, or "" """
    k, ab, h, rbi, hr = r[0], r[1], r[3], r[4], r[5]
    nm = x.last(k)
    sd = f"{seed}{k}hx"
    if x.post:  # (the schedule holds only October's games then: no season to set it against)
        return old_club(x, g, k, t, opp, sd)
    pk = lambda tag, *o: pick(sd + tag, *o)
    num = N._num
    run, full = club_boxes(x, t, g)
    mine = []  # (his games before this one, newest first: (game, his line, box))
    for q, bx in run:
        row = next((rr for rr in bx["bat"].get(t, []) if rr[0] == k), None)
        if row and (row[1] or row[6]):
            mine.append((q, row, bx))
    # (season claims only when he's been with the club since its first game: no line elsewhere missed)
    first_game = run[-1][1] if run else None
    whole = full and run and any(rr[0] == k for rr in first_game["bat"].get(t, []))
    if hr >= 2 and whole and len(mine) >= 10:
        n = sum(1 for _, row, _ in mine if row[5] >= 2)
        if n == 0:
            return pk("m", f"It was the first multi-homer game of the season for {nm}",
                      f"It took {num(len(mine) + 1)} games, but {nm} finally had a {num(hr)}-homer day",
                      f"{nm} hadn't hit two in a game all year",
                      f"It was {nm}'s first two-homer game this season",
                      f"It was his first multi-homer game of the year", f"Two homers in a game, finally, for {nm}")
        if n >= 2:
            nth = N.ORD_WORDS[min(n + 1, len(N.ORD_WORDS) - 1)]
            return pk("n", f"It's already his {nth} multi-homer game this season",
                      f"That makes {num(n + 1)} multi-homer games this year for {nm}",
                      f"{nm} has now hit two or more in a game {num(n + 1)} times this season",
                      f"Multi-homer game No. {n + 1} for {nm} this season", f"{nm} has made a habit of it: {num(n + 1)} multi-homer games",
                      f"It's the {inning(n + 1)} time this season {nm} has homered twice or more")
    if hr:
        pit = _hr_pitchers(x.c["box"].get(N.game_key(g)) or {}, k, t) if x.c.get("box") else None
        lefty = [p for p in (pit or []) if p is not None and x.db.pos(p) == "LHP"]
        if lefty and whole and all("moments" in bx and "pen" in bx for _, _, bx in mine):
            before = [_hr_pitchers(bx, k, t) or [] for _, row, bx in mine if row[5]]
            known = all(None not in b_ for b_ in before)
            off_l = sum(1 for b_ in before for p in b_ if x.db.pos(p) == "LHP")
            tot = sum(len(b_) for b_ in before)
            if known and off_l == 0 and tot >= 3:
                ln = x.name(lefty[0])
                return pk("l", f"The homer was his first off a lefty this year; the {num(tot)} before it had all "
                               "come off right-handers",
                          f"{nm} took {ln} deep for his first home run off a left-hander this season",
                          f"All {num(tot)} of his homers before that had come off righties",
                          f"{nm} had homered only off righties until this one", f"Lefties had kept him in the park all year until now",
                          f"He finally got a lefty: {nm} took {ln} deep for his first homer off a left-hander this year")
        gap = 0
        st_ = x.stats["bat"].get(k) or {}
        need = max(12, 2 * st_.get("g", 0) / st_["hr"]) if st_.get("hr") else 12  # (a long wait for him)
        for q, row, _ in mine:
            if row[5]:
                if gap >= need:
                    return pk("d", f"The homer was his first since {_ap_date(q['day'])}, a stretch of {num(gap)} games",
                              f"{nm} had gone {num(gap)} games without a home run before that one",
                              f"The homer ended {an(gap)} {gap}-game drought for {nm}",
                              f"{nm} hadn't gone deep since {_ap_date(q['day'])}",
                              f"It was {nm}'s first home run in {num(gap)} games", f"The power drought is over for {nm}: {num(gap)} games")
                break
            gap += 1
        else:
            if whole and gap >= 15:
                return pk("f", f"The homer was his first of the season, in his {inning(gap + 1)} game",
                          f"{nm} had gone his first {num(gap)} games without a home run",
                          f"It was {nm}'s first home run of the year",
                          f"{nm} finally got his first homer of the season, in game No. {gap + 1}", f"Home run No. 1 for {nm}, finally",
                          f"{nm} had been waiting all season for that one")
    if h:
        n_g = n_ab = 0
        for _, row, _ in mine:
            if not row[1]:
                continue
            if row[3]:
                if n_g >= 4 and n_ab >= 12:
                    return pk("s", f"That snapped an 0-for-{n_ab} skid",
                              f"{nm} came in 0-for-{n_ab} over his last {num(n_g)} games",
                              f"It ended a slump for {nm}, who had gone hitless in his last {num(n_g)} games",
                              f"He'd been 0-for-{n_ab} over his previous {num(n_g)} games", f"He'd been in a {n_ab}-at-bat funk",
                              f"Hits had been hard to find for {nm}: 0-for-{n_ab}")
                break
            n_g, n_ab = n_g + 1, n_ab + row[1]
        n_s = 1
        for _, row, _ in mine:
            if not row[1]:
                continue
            if not row[3]:
                if n_s >= 10:
                    return pk("t", f"He has hit safely in {num(n_s)} straight games",
                              f"That's {num(n_s)} straight games with a hit for {nm}",
                              f"His hitting streak is up to {num(n_s)} games",
                              f"{nm} has a hit in {num(n_s)} games in a row now", f"The hitting streak reaches {num(n_s)} for {nm}",
                              f"{nm} keeps it going: {num(n_s)} straight games with a hit")
                break
            n_s += 1
    if h >= 3 and whole and len(mine) >= 20 and h > max(row[3] for _, row, _ in mine):
        return pk("h", f"The {num(h)} hits were a season high for {nm}",
                  f"No game this season had brought him more than {num(h - 1)} hits",
                  f"It was his first {num(h)}-hit game of the season",
                  f"{nm} hadn't had {num(h)} hits in a game all year", f"It was {nm}'s best day at the plate this year",
                  f"He hadn't had a day like it at the plate all season: {num(h)} hits")
    if h >= 3 or hr >= 2 or rbi >= 4:
        games = [q for q in x.save.get("games") or [] if q.get("played") and q["day"] < g["day"]
                 and N.day(q["day"]).year == N.day(g["day"]).year]
        per = collections.defaultdict(list)
        for q in games:
            per[q["home"]].append(q["ar"])
            per[q["away"]].append(q["hr"])
        if len(per.get(opp, [])) >= 15:
            order = sorted(per, key=lambda c_: sum(per[c_]) / len(per[c_]))
            rk = order.index(opp) + 1
            avg = sum(per[opp]) / len(per[opp])
            O = x.club(opp)
            if rk <= 3:
                best = {1: "the fewest", 2: "the second-fewest", 3: "the third-fewest"}[rk]
                staff = {1: "the best", 2: "the second-best", 3: "the third-best"}[rk]
                return pk("p", f"He did it against the {O}, who came in allowing {best} runs in baseball "
                               f"({avg:.1f} a game)",
                          f"The {O} don't give up much: {avg:.1f} runs a game coming in, {best} in baseball",
                          f"That came against {staff} pitching staff in the majors: the {O} had been giving up "
                          f"{avg:.1f} runs a game",
                          f"Not many hitters have done that to the {O}, who have allowed {best} runs in baseball",
                          f"The {O}, with {staff} pitching in the game, rarely give up days like that",
                          f"Runs are hard to come by against the {O}, who allow {avg:.1f} a game, {best} in baseball")
    md = mood_of(x, k, team=t, within=30)
    if md and md["kind"] == "bat" and md["day"] < g["day"]:  # (he'd said he wants to play: making his case)
        return pick(sd + "md", f"{nm}, who has said he wants to play more, made his case",
                    f"It was a statement from {nm}, who has said he isn't happy with his playing time",
                    f"{nm} has said he wants to play every day; games like this help his case",
                    f"That's the kind of day {nm}, who has said he wants more playing time, has been waiting for",
                    f"{nm} has been asking for more at-bats. This is how to get them")
    return vs_team(x, g, r, t, opp, seed) or old_club(x, g, k, t, opp, sd) or tool_line(x, k, r, sd)


def tool_line(x, k, r, seed):
    """A big day that shows what the scouts say about him: two homers from a top power hitter, three hits from a top
    contact hitter. One sentence, or "" """
    rt = (x.save.get("ratings") or {}).get(k)
    if not rt:
        return ""
    con, pow_ = 0.3 * rt[0] + 0.7 * rt[2], 0.3 * rt[1] + 0.7 * rt[3]
    nm = x.last(k)
    if r[5] >= 2 and pow_ >= 85:
        return pick(seed + "tl", "That's the power the scouts rave about", f"It was a reminder of {nm}'s raw power",
                    f"Few hitters have {nm}'s kind of power, and it showed", "That's what light-tower power looks like", f"{nm} showed why his power is feared", "That's elite power on display")
    if r[3] >= 3 and con >= 85:
        return pick(seed + "tl", f"{nm} does this a lot: few hitters put the bat on the ball like he does",
                    "It was a showcase for one of the best contact hitters around",
                    f"Bat-to-ball skills like {nm}'s make days like this common", f"It was classic {nm}: line drives everywhere",
                    f"{nm} just keeps putting the ball in play", f"It's what {nm} does: hit")
    return ""


def old_club(x, g, k, t, opp, seed, pitcher=False, pen=None):
    """A good day against the club he left: the one that traded him, or the one he left as a free agent (his last
    move: from them to this club, within two years and a half; pen: "save" or "win" for a reliever who finished
    them off or held them down). One sentence, or "" """
    led = x.save.get("ledger") or {}
    last = None  # (day, from, to, how)
    for tr in list(led.get("trades") or []) + list(x.save.get("trades") or []):
        if tr["day"] > g["day"] or len(tr["sides"]) != 2:
            continue
        for j, sd in enumerate(tr["sides"]):
            if k in sd["players"] and (last is None or tr["day"] > last[0]):
                last = (tr["day"], sd["team"], tr["sides"][1 - j]["team"], "trade")
    for d_ in N.deals_of(led, k):
        if d_.get("kind") != "signed" or not d_.get("old") or d_["day"] > g["day"]:
            continue
        if last is None or d_["day"] > last[0]:
            last = (d_["day"], d_["old"][2], d_["team"], "winter" if not d_.get("live") else "signed", d_["season"])
    if not last or last[1] != opp or last[2] != t or g["day"] - last[0] > 900:
        return ""
    then, now = N.day(last[0]), N.day(g["day"])
    mon = N.AP_MONTHS[then.month - 1].rstrip(".")
    mon = {"Jan": "January", "Feb": "February", "Aug": "August", "Sept": "September", "Oct": "October",
           "Nov": "November", "Dec": "December"}.get(mon, mon)
    O, C, nm = x.club(opp), x.club(t), x.last(k)
    if last[3] == "winter":  # (signed in the offseason before his deal's first season)
        yr = last[4]
        when = ("this past winter" if yr == now.year else "the winter before last" if yr == now.year - 1 else
                f"before the {yr} season")
    else:
        when = ("less than two weeks ago" if g["day"] - last[0] < 14 else f"in {mon}" if then.year == now.year
                else f"last {mon}" if then.year == now.year - 1 else f"in {then.year}")
    yrs = len(club_years(x, k, opp, 1900, now.year))  # (his seasons with them)
    stay = f"after {N._num(yrs)} seasons" if yrs >= 3 else ""
    sd = seed + "oc"
    if pen:  # (a reliever against his old club)
        deal = next((d_ for d_ in reversed(N.deals_of(led, k)) if d_["day"] == last[0]), None)
        more = last[3] == "winter" and deal and deal["pay"] >= 2_000_000 and deal["old"][0] and \
            deal["pay"] >= 1.25 * deal["old"][0]
        how = {"trade": f"the {O} traded him to the {C} {when}",
               "winter": f"he left the {O} as a free agent {when}",
               "signed": f"he left the {O} for the {C} {when}"}[last[3]]
        who_ = {"trade": f"whom the {O} traded to the {C} {when}",
                "winter": f"who left the {O} as a free agent {when}",
                "signed": f"who left the {O} for the {C} {when}"}[last[3]]
        them = {"trade": f"they traded him to the {C} {when}", "winter": f"he left as a free agent {when}",
                "signed": f"he left for the {C} {when}"}[last[3]]
        if pen == "save":
            o = [f"{nm} closed the door on his old club; {how}",
                 f"{nm} slammed the door on the {O}, who " + ("sent him to the " + C if last[3] == "trade" else
                                                               "watched him leave") + f" {when}",
                 f"The last outs came from a familiar face: {nm}, {who_}",
                 f"The {O} " + ("traded" if last[3] == "trade" else "lost") + f" {nm} {when}, and he finished them off"]
            if more:
                o += [f"{nm}, who turned down the {O} for {x.poss(t)} money {when}, slammed the door on them",
                      f"The {O} couldn't keep him {when}; {nm} got the last outs against them"]
            if stay:
                o.append(f"{cap(stay)} with the {O}, {nm} got the last outs against them; {them}")
        else:
            o = [f"{nm} held his old club scoreless in relief; {how}",
                 f"{nm}, {who_}, kept them off the board out of the bullpen",
                 f"{nm} kept his old club off the board; {how}"]
            if more:
                o.append(f"{nm}, who left the {O} for a bigger deal {when}, held them scoreless in relief")
        return pick(sd, *o)
    if last[3] == "trade":
        o = [f"It came against his old club; the {O} traded him to the {C} {when}",
             f"{nm} did it against the {O}, who traded him away {when}",
             f"The {O} might want that one back: they shipped {nm} to the {C} {when}",
             f"It was a reunion of sorts; the {O} dealt him away {when}"]
        if pitcher:
            o += [f"The {O} saw what they gave up: they dealt {nm} to the {C} {when}",
                  f"He was at his best against the club that traded him {when}",
                  f"{nm} shut down the {O}, the club that sent him to the {C} {when}"]
        else:
            o += [f"The {O} got a long look at what they gave up: they dealt {nm} to the {C} {when}",
                  f"The {O} traded him {when}, and he made them pay for it",
                  f"Facing the club that traded him {when}, {nm} delivered"]
        if stay:
            o += [f"The {O} traded him {when} {stay} with the club; he didn't forget",
                  f"{cap(stay)} with the {O}, {nm} was traded to the {C} {when}. They got a reminder of what he can do"]
        return pick(sd, *o)
    if last[3] == "signed":  # (in the season: not the winter's free agency)
        return pick(sd, f"It came against his old club; {nm} left the {O} to sign with the {C} {when}",
                    f"{nm} did it against the {O}, the club he left for the {C} {when}",
                    f"The {O} got a look at what they let go: {nm} signed with the {C} {when}",
                    f"{nm} left the {O} for the {C} {when}, and he showed them no mercy",
                    f"The {O} saw their old teammate {nm} up close; he left for the {C} {when}",
                    f"Facing the club he left {when}, {nm} delivered" if not pitcher else
                    f"Facing the club he left {when}, {nm} was sharp")
    deal = next((d_ for d_ in reversed(N.deals_of(led, k)) if d_["day"] == last[0]), None)
    pay, was = (deal["pay"], deal["old"][0]) if deal else (0, 0)
    more = pay >= 2_000_000 and was and pay >= 1.25 * was  # (he left for the money)
    dollars = (f"${pay / 1e6:.1f} million".replace(".0 million", " million") if pay >= 1_000_000 else
               f"${pay // 1000:,},000")
    o = [f"It came against his old club; {nm} left the {O} as a free agent {when}",
         f"{nm} did it against the {O}, the club he left in free agency {when}",
         f"The {O} got a look at what they let go: {nm} signed with the {C} {when}"]
    o.append(f"The {O} let him go in free agency {when}; he didn't let them forget it" if pitcher else
             f"The {O} let him walk in free agency {when}, and he made them pay for it")
    if more:
        o = o[:2] + [f"{nm} left the {O} {when} for a bigger deal with the {C}, worth {dollars} a year",
                     f"The {O} couldn't keep him: {nm} took {dollars} a year from the {C} {when}",
                     f"{nm} spurned the {O} for {x.poss(t)} money {when}",
                     f"{nm} chose {x.poss(t)} offer over {x.poss(opp)} {when}, and it showed",
                     f"Against the club he turned down {when}, {nm} " + ("was sharp" if pitcher else "delivered")]
    if stay:
        o.append(f"{cap(stay)} with the {O}, {nm} signed with the {C} {when}; his old club got a good look at him")
    return pick(sd, *o)

def vs_team(x, g, r, t, opp, seed, pitcher=False):
    """His season against this club, from his club's box scores (every game this season, and with the club all
    year): a starter's record and ERA in his starts against them, a hitter's average and homers. One sentence when
    it stands out (and fits the day he had), or "" """
    k = r[0]
    if x.post:
        return ""
    run, full = club_boxes(x, t, g)
    if not full or not run or moved_this_year(x, g, k):
        return ""
    num, O, nm = N._num, x.club(opp), x.last(k)
    sd = f"{seed}{k}vs"
    games = [(q, bx) for q, bx in run if opp in (q["home"], q["away"])]
    if pitcher:
        starts = [bx["pit"][t][0] for _, bx in games if bx["pit"].get(t) and bx["pit"][t][0][0] == k]
        starts.append(r)
        if len(starts) < 3 or any(s_[4] is None for s_ in starts):
            return ""
        outs, er = sum(s_[1] for s_ in starts), sum(s_[4] for s_ in starts)
        if outs < 45:
            return ""
        era = 27 * er / outs
        w = sum(1 for s_ in starts if len(s_) > 7 and s_[7] == "W")
        l_ = sum(1 for s_ in starts if len(s_) > 7 and s_[7] == "L")
        e_ = f"{era:.2f}"
        rec = f"{w}-{l_} with {an(e_)} {e_} ERA" if w + l_ else f"{an(e_)} {e_} ERA"
        n, today = len(starts), (r[3] if r[3] is not None else r[4])
        if era <= 2.5 and today <= 3:
            o = [f"He's {rec} in {num(n)} starts against the {O} this season",
                 f"That's {num(n)} starts against the {O} this year, and {nm} has allowed {num(er)} earned "
                 f"run{'s' if er != 1 else ''} in {ip(outs)} innings",
                 f"The {O} haven't solved him this year: {rec} in {num(n)} starts"]
            if w >= 3 and not l_:
                o += [f"{nm} has owned the {O} this year, {w}-0 in {num(n)} starts",
                      f"He's beaten the {O} {num(w)} times this season without a loss"]
            return pick(sd, *o)
        if era >= 6 and today >= 4:
            return pick(sd, f"The {O} have his number: {rec} in {num(n)} starts against them this year",
                        f"He's {rec} in {num(n)} starts against the {O} this season",
                        f"It's been a tough matchup all year for {nm}: {an(e_)} {e_} ERA in {num(n)} starts against "
                        f"the {O}", f"The {O} hit him hard again: {rec} in {num(n)} starts this season",
                        f"{nm} just can't solve the {O}: {rec} in {num(n)} starts", f"Another rough one against the {O}, now {rec} against them")
        return ""
    lines = [row for _, bx in games for row in bx["bat"].get(t, []) if row[0] == k and (row[1] or row[6])]
    lines.append(r)
    ab, h, hr = sum(q[1] for q in lines), sum(q[3] for q in lines), sum(q[5] for q in lines)
    n = len(lines)
    if n < 4 or ab < 16:
        return ""
    avg = f"{h / ab:.3f}".lstrip("0")
    if h / ab >= 0.38:
        o = [f"He's hitting {avg} against the {O} this season ({h}-for-{ab})",
             f"The {O} haven't figured him out: {nm} is {h}-for-{ab} against them this year",
             f"{nm} has hit the {O} hard all season, {h}-for-{ab} in {num(n)} games"]
        if hr >= 3:
            o.append(f"{nm} is hitting {avg} with {num(hr)} homers against the {O} this year")
        return pick(sd, *o)
    if hr >= 4 and hr * 4 >= n:
        return pick(sd, f"That's {num(hr)} homers in {num(n)} games against the {O} this season",
                    f"{nm} has taken the {O} deep {num(hr)} times this year", f"He loves hitting against the {O}: {num(hr)} homers in {num(n)} games",
                    f"The {O} have seen {num(hr)} homers from {nm} this year", f"{nm} owns the {O}: {num(hr)} homers this season",
                    f"Against the {O}: {num(hr)} homers in {num(n)} games for {nm}")
    return ""


def moved_this_year(x, g, k):
    """traded, or signed with a new club, this season before this game (his season's lines aren't all his club's)"""
    yr = N.day(g["day"]).year
    led = x.save.get("ledger") or {}
    for tr in list(led.get("trades") or []) + list(x.save.get("trades") or []):
        if tr["day"] <= g["day"] and N.day(tr["day"]).year == yr and any(k in sd["players"] for sd in tr["sides"]):
            return True
    return any(d_.get("kind") == "signed" and d_.get("live") and d_["season"] == yr and d_["day"] <= g["day"]
               for d_ in N.deals_of(led, k))


def save_note(x, g, box, t, k, seed):
    """The closer who saved it, against his season (his club's box scores before): a round number of saves, or a
    long run of appearances without a run. A sentence, or "" """
    rr = next((r for r in box["pit"].get(t, []) if r[0] == k), None)
    if rr is None or (rr[3] if rr[3] is not None else rr[4]) or x.post:
        return ""
    run, full = club_boxes(x, t, g)
    nm, num = x.last(k), N._num
    apps = [next(p for p in bx["pit"][t] if p[0] == k) for _, bx in run if any(p[0] == k for p in bx["pit"].get(t, []))]
    sd = f"{seed}{k}sv"
    if full and not moved_this_year(x, g, k):
        n = sum(1 for p in apps if len(p) > 7 and p[7] == "S") + 1
        if n in (10, 20, 25, 30, 35, 40, 45, 50) or n > 50:
            return pick(sd, f"It was his {inning(n)} save of the season.",
                        f"That's {num(n)} saves this year for {nm}.",
                        f"{nm} is up to {num(n)} saves.",
                        f"It was save No. {n} for {nm}.", f"Save No. {n} on the year for {nm}.", f"{nm} reached {num(n)} saves.")
    clean = 1
    for p in apps:
        if p[3] if p[3] is not None else p[4]:
            break
        clean += 1
    else:
        if not full or moved_this_year(x, g, k):
            return ""  # (the boxes ran out before the run did: no telling how long it is)
        clean = 0  # (no run allowed all season: said only with enough outings)
        if len(apps) + 1 >= 15:
            return pick(sd, f"{nm} still hasn't allowed a run this season, {num(len(apps) + 1)} appearances in.",
                        f"{nm} has yet to be scored on this year in {num(len(apps) + 1)} outings.",
                        f"{num(len(apps) + 1).capitalize()} appearances, no runs: {nm} has been spotless this season.",
                        f"Nobody has scored off {nm} this year ({num(len(apps) + 1)} outings).",
                        f"{nm} has a zero in the runs column all season, {num(len(apps) + 1)} games in.",
                        f"{nm}'s ERA is still spotless after {num(len(apps) + 1)} appearances.")
    if clean >= 8:
        return pick(sd, f"{nm} hasn't been scored on in {num(clean)} straight appearances.",
                    f"That's {num(clean)} scoreless outings in a row for {nm}.",
                    f"{nm} has now gone {num(clean)} straight appearances without allowing a run.",
                    f"It's been {num(clean)} outings since anyone scored off {nm}.", f"{nm}'s scoreless streak is at {num(clean)} appearances.",
                    f"{nm} has put up zeros {num(clean)} times running.")
    return ""


def pen_context(x, g, box, win, lose, seed):
    """Each bullpen's night against its season (the box scores of its club's games before): a closer's first blown
    save or a rare rough night, a pen that has given up runs in several straight games, or one that hasn't. [sentences]"""
    out = []
    if x.post:
        return out
    num = N._num
    pk = lambda tag, *o: pick(f"{seed}px{tag}", *o)
    pen_runs = lambda rows: (sum((rr[3] if rr[3] is not None else (rr[4] or 0)) for rr in rows[1:])
                             if len(rows) > 1 else None)
    runs_of = lambda rr: rr[3] if rr[3] is not None else (rr[4] or 0)

    def blown(bx, q, t, k):
        """did he blow a save here (came on in the seventh or later, ahead by one to three, and left it lost)? None
        without the game's record of each change"""
        pen_ = (bx.get("pen") or {}).get(t)
        rows = bx["pit"].get(t, [])
        if not pen_ or len(pen_) != len(rows):
            return None
        final = (q["hr"] - q["ar"]) if t == q["home"] else (q["ar"] - q["hr"])
        for j in range(1, len(pen_)):
            if pen_[j][0] != k:
                continue
            lead_in = pen_[j - 1][3]
            lead_out = pen_[j][3] if j < len(pen_) - 1 else final
            return pen_[j][1] >= 6 and 0 < lead_in <= 3 and lead_out <= 0
        return False
    used = set()

    def pk2(tag, *o):  # (two clubs' streaks in one story: told two ways)
        i = zlib.crc32(f"{seed}px{tag}".encode()) % len(o)
        while i in used and len(used) < len(o):
            i = (i + 1) % len(o)
        used.add(i)
        return o[i]
    for t in (win, lose):
        rows = box["pit"].get(t, [])
        if len(rows) < 2 or any(rr[3] is None and rr[4] is None for rr in rows):
            continue
        run, full = club_boxes(x, t, g)
        C = x.club(t)
        said = False
        # (the closer: the most saves in the boxes, the whole season's)
        if full and len(run) >= 20:
            saves = collections.Counter(rr[0] for _, bx in run for rr in bx["pit"].get(t, [])
                                        if len(rr) > 7 and rr[7] == "S")
            for rr in rows[1:]:
                k = rr[0]
                if saves.get(k, 0) < 8 or saves.most_common(1)[0][0] != k or not runs_of(rr) or \
                        moved_this_year(x, g, k):
                    continue
                nm, sv = x.last(k), saves[k]
                apps = [(q, bx, next(p for p in bx["pit"][t] if p[0] == k)) for q, bx in run
                        if any(p[0] == k for p in bx["pit"].get(t, []))]
                b_now = blown(box, g, t, k)
                b_then = [blown(bx, q, t, k) for q, bx, _ in apps]
                if b_now and None not in b_then and not any(b_then):
                    out.append(pk(f"b{k}", f"It was the first blown save of the season for {nm}, who had converted "
                                            f"his first {num(sv)} chances",
                                  f"{nm} had been perfect in save chances, {sv} for {sv}, until then",
                                  f"Until then {nm} hadn't blown a save all year ({sv} for {sv})",
                                  f"{nm} came in {sv} for {sv} in save chances", f"It was {nm}'s first blown save after {num(sv)} straight conversions",
                                  f"{nm} had converted every chance this season, {num(sv)} of them, until this one") + ".")
                    said = True
                    break
                hit = sum(1 for _, _, p in apps if runs_of(p))
                if len(apps) >= 15 and hit * 4 <= len(apps) and (t == lose or b_now):
                    o = [f"It was a rare rough night for {nm}, who came in with {num(sv)} saves and had been scored on "
                         f"in just {num(hit)} of {num(len(apps))} appearances",
                         f"That doesn't happen often to {nm}: he'd allowed runs in only {num(hit)} of his "
                         f"{num(len(apps))} outings before this one"]
                    if hit == 0:
                        o = [f"It was the first time all season {nm} had been scored on, in his "
                             f"{inning(len(apps) + 1)} appearance",
                             f"{nm} hadn't allowed a run all year before that, {num(len(apps))} appearances and "
                             f"{num(sv)} saves"]
                    out.append(pk(f"r{k}", *o) + ".")
                    said = True
                    break
        if said:
            continue
        now = pen_runs(rows)
        n = 0
        ended = False
        for _, bx in run:
            pr = pen_runs(bx["pit"].get(t, []))
            if pr is None:  # (a complete game: no bullpen that day, neither way)
                continue
            if (pr > 0) != (now > 0):
                ended = True
                break
            n += 1
        if not ended:
            continue
        if now > 0 and n + 1 >= 4:
            out.append(pk2(f"u{t}", f"The {C} bullpen has now given up runs in {num(n + 1)} straight games.",
                           f"It's {num(n + 1)} games running now that the {C} bullpen has been scored on.",
                           f"The {C} relievers have allowed at least a run in {num(n + 1)} straight games.",
                           f"That's {num(n + 1)} games in a row the {C} pen has given up runs.",
                           f"The {C} bullpen has been scored on in {num(n + 1)} consecutive games.",
                           f"The {C} still can't get a clean game from the pen: {num(n + 1)} straight with a run "
                           "allowed."))
        elif now == 0 and n + 1 >= 5:
            out.append(pk2(f"z{t}", f"The {C} bullpen hasn't allowed a run in {num(n + 1)} straight games.",
                           f"That's {num(n + 1)} games running without a run off the {C} pen.",
                           f"The {C} relievers have now gone {num(n + 1)} games without giving up a run.",
                           f"The {C} bullpen has put up zeros in {num(n + 1)} straight games.",
                           f"Nobody has scored off the {C} bullpen in {num(n + 1)} games.", f"The {C} relief corps has {num(n + 1)} straight scoreless games."))
    return out


def box_paragraphs(x, box, win, lose, seed, g=None):
    """What the box score says: the winners' best at the plate, the losers' best, the starters, the decisions; and
    the star of the game ([text], star player or None)"""
    out = []
    bw, bl = box["bat"].get(win, []), box["bat"].get(lose, [])
    pw, pl = box["pit"].get(win, []), box["pit"].get(lose, [])
    stars = []
    named = set()  # (players named already: the last name after that)
    rare, covered, pit_told = rare_lines(x, box, win, lose, seed)
    plays, clutch = play_lines(x, box, g, win, lose, seed)
    if rare or plays:
        out.append(" ".join(plays + rare))
        named |= covered | pit_told | clutch
        stars += [(99, k) for k in covered] + [(50, k) for k in clutch]
    hot = sorted((r for r in bw if (r[3] >= 2 or r[5] or r[4] >= 2) and r[0] not in covered), key=bat_score,
                 reverse=True)[:2]
    verbs = []  # (the verb each hitter's line used: "went", "homered" ... the next one says it another way)

    def words_for(r, second=False):
        nm_ = x.name(r[0])
        w_ = bat_words(x, r, seed, second)
        for j in range(5):
            v = w_[len(nm_):].split()[0] if w_.startswith(nm_) else w_.split()[0]
            if v not in verbs:
                break
            w_ = bat_words(x, r, f"{seed}{j}", second)
        verbs.append(w_[len(nm_):].split()[0] if w_.startswith(nm_) else w_.split()[0])
        return w_
    if hot:
        first = words_for(hot[0])
        lead = "" if first.startswith(x.name(hot[0][0]) + "'") or bat_score(hot[0]) < 4 else \
            pick(seed + "b", "For the {W}, ", "", "At the plate for the {W}, ", "Leading {P} offense, ", "", "") \
            .replace("{W}", x.club(win)).replace("{P}", x.poss(win))
        para = cap(lead + first) + "."
        hx = hit_context(x, g, hot[0], win, lose, seed) if g else ""  # (against his season)
        if hx:
            para += " " + cap(hx) + "."
        if len(hot) > 1:
            second = words_for(hot[1], True)
            end = second.split()[-1]
            plain = end not in N.NUMBERS and end not in ("RBI", "base", "bases", "times", "twice") and "," not in second and \
                not second.startswith(x.name(hot[1][0]) + "'")
            tail = pick(seed + "t", "", "", " as well", ", too") if plain else ""
            para += " " + cap(second) + tail + "."
        out.append(para)
        named.update(r[0] for r in hot)
        stars += [(bat_score(r) * 6, r[0]) for r in hot]
    cold = sorted((r for r in bl if (r[3] >= 2 or r[5]) and r[0] not in covered), key=bat_score, reverse=True)[:1]
    if cold:
        w_ = words_for(cold[0])
        nm = x.name(cold[0][0])
        after = w_[len(nm) + 1:] if w_.startswith(nm + " ") else None
        opts = [f"For the {x.club(lose)}, {w_}.", f"{cap(w_)} for the {x.club(lose)}.",
                f"{cap(w_)} in a losing effort.", f"{cap(w_)} in defeat."]
        if after and not w_.startswith(nm + "'") and not after.startswith("was "):
            opts += [f"The {x.club(lose)} got a good day from {nm}, who {after}.",
                     f"{nm} {after}, but it wasn't enough for the {x.club(lose)}."]
        cx = hit_context(x, g, cold[0], lose, win, seed + "c") if g else ""
        out.append(pick(seed + "c", *opts) + (" " + cap(cx) + "." if cx else ""))
        named.add(cold[0][0])
    dec = {}
    for rows in (pw, pl):
        for r in rows:
            if len(r) > 7 and r[7] in ("W", "L", "S"):
                dec[r[7]] = r[0]
    told = set()
    lines = []
    for t, rows in ((win, pw), (lose, pl)):
        if not rows:
            continue
        r = rows[0]
        k = r[0]
        if k in pit_told:  # (his no-hitter said already)
            named.add(k)
            continue
        o_ = lose if t == win else win
        words = pit_words(x, r, seed, o_)
        nm = x.name(k)
        mine = next((d for d, p in dec.items() if p == k), None)
        if mine in ("W", "L") and words.startswith(f"{nm} allowed "):  # (the decision in his line)
            words = (f"{nm} {pick(seed + 'd', 'got the win', 'picked up the win', 'earned the win') if mine == 'W' else pick(seed + 'd', 'took the loss', 'was saddled with the loss', 'was tagged with the loss')}, allowing" +
                     words[len(nm) + len(" allowed"):])
            told.add(k)
        elif mine in ("W", "L") and words.startswith(nm) and "," not in words and pick(f"{seed}{k}dd", 0, 1):  # (or after it)
            words += pick(f"{seed}{k}de", " and got the win", " to earn the win", " and picked up the win") \
                if mine == "W" else pick(f"{seed}{k}de", " and took the loss", " and was tagged with the loss",
                                          " and absorbed the loss")
            told.add(k)
        if words.startswith("The "):  # ("The Royals tagged Nate Cornejo ...": the club's said, or plain from it)
            pass
        elif t == lose or pick(f"{seed}{k}st", 0, 0, 1):  # ("Giants starter Matt Cain ...")
            words = (f"{x.club(t)} starter {words}" if pick(f"{seed}{k}sp", 0, 1) or t == win else
                     f"For the {x.club(t)}, {words}")
        named.add(k)
        lines.append(words)
        if t == win:
            stars.append((pit_score(r) - 10, k))
        ctx_ = gem_context(x, g, k, r, o_, seed, t, x.c.get("box")) if g else ""  # (against the season)
        if not ctx_ and g:  # (his season against them)
            ctx_ = vs_team(x, g, r, t, o_, seed, pitcher=True)
        if not ctx_ and g and r[1] >= 18 and (r[3] if r[3] is not None else (r[4] or 0)) <= 2:
            ctx_ = old_club(x, g, k, t, o_, seed, pitcher=True)
        if ctx_:
            lines.append(ctx_)
    if lines:
        out.append(" ".join(cap(l) + "." for l in lines))
    extra = pen_lines(x, box, g, win, lose, seed) + (pen_context(x, g, box, win, lose, seed) if g else [])
    if extra:
        out.append(" ".join(extra))
    nm = lambda k: x.last(k) if k in named else x.name(k)
    bits = []
    if "W" in dec and dec["W"] not in told:
        bits.append(pick(seed + "w", f"{nm(dec['W'])} got the win", f"the win went to {nm(dec['W'])}",
                         f"{nm(dec['W'])} picked up the win", f"{nm(dec['W'])} was credited with the win", f"{nm(dec['W'])} earned the win",
                         f"the victory went to {nm(dec['W'])}"))
    if "L" in dec and dec["L"] not in told:
        bits.append(pick(seed + "l", f"{nm(dec['L'])} took the loss", f"{nm(dec['L'])} was charged with "
                         "the loss", f"the loss went to {nm(dec['L'])}", f"{nm(dec['L'])} was tagged with the loss", f"{nm(dec['L'])} absorbed the loss",
                         f"{nm(dec['L'])} was handed the loss"))
    if "S" in dec:
        sv = next((r for r in pw if r[0] == dec["S"]), None)
        one = sv is not None and sv[1] == 3 and not (sv[3] or 0)  # (a clean ninth)
        bits.append(pick(seed + "s", f"{nm(dec['S'])} earned the save", f"{nm(dec['S'])} closed it out "
                         "for the save", f"{nm(dec['S'])} got the last outs for the save",
                         f"{nm(dec['S'])} pitched a scoreless ninth for the save" if one else
                         f"{nm(dec['S'])} finished it for the save", f"{nm(dec['S'])} nailed down the save"))
    if bits:
        if len(bits) == 1:
            out.append(cap(bits[0]) + ".")
        elif len(bits) == 2 and pick(seed + "j", 0, 1):
            out.append(cap(bits[0]) + " and " + bits[1] + ".")
        else:
            out.append(cap("; ".join(bits)) + ".")
        sn = save_note(x, g, box, win, dec.get("S"), seed) if g and "S" in dec else ""
        if not sn and g:  # (or a reliever who finished off, or held down, his old club)
            for role_, kk in (("save", dec.get("S")), ("win", dec.get("W"))):
                rr = next((r for r in pw[1:] if r[0] == kk), None) if kk is not None else None
                if rr and not (rr[3] if rr[3] is not None else rr[4]) and rr[1] >= (1 if role_ == "save" else 3):
                    sn = old_club(x, g, kk, win, lose, seed, pen=role_)
                    sn = cap(sn) + "." if sn else ""
                    if sn:
                        break
        if sn:
            out[-1] += " " + sn
    star = max(stars)[1] if stars else None
    return out, star


def club_leaders(x, t):
    """(the club's best hitter by OPS, its best pitcher by ERA), each (key, line) or None"""
    g = x.stats.get("games", {}).get(t, 0) or 1
    bats = [(N.obp(s) + N.slg(s), k) for k, s in x.stats["bat"].items() if s.team == t and s.get("ab", 0) >= 2.5 * g]
    pits = [(27 * s["er"] / s["outs"], k) for k, s in x.stats["pit"].items() if s.team == t and s.get("outs", 0) >= g]
    hb = max(bats)[1] if bats else None
    hp = min(pits)[1] if pits else None
    return hb, hp


def next_game(x, t, after):
    """the club's next game on the schedule after day `after` (played or not), or None"""
    for g in sorted(x.save["games"], key=lambda g: g["day"]):
        if g["day"] > after and t in (g["home"], g["away"]):
            return g
    return None


def next_line(x, t, g, v=0):
    """ "The Royals host the Tigers on Monday." for a game to come; "Next time out, the Royals beat the Tigers 5-3
    on Monday." for one already played (v: which way of saying it)"""
    ng = next_game(x, t, g["day"])
    if not ng:
        return ""
    opp = ng["away"] if ng["home"] == t else ng["home"]
    d = N.day(ng["day"])
    when = d.strftime("%A") + (f" ({N.AP_MONTHS[d.month - 1]} {d.day})" if ng["day"] - g["day"] > 6 else "")
    T, O = x.club(t), x.club(opp)
    shared = sum(1 for f in x.db.franchises if x.db.city(f) == x.db.city(opp)) > 1  # (New York: which club)
    was = g["away"] if g["home"] == t else g["home"]
    if not ng["played"] and x.post and opp != was:  # (a new postseason series: name it)
        home = ng["home"] == t
        lg_ = lambda c_: int(x.db.teams.get(c_, {}).get(4, -1))
        al = ("AL", "NL")[lg_(t)] if lg_(t) in (0, 1) else ""
        sr_ = next((sr for sr in x.c.get("series_all") or [] if {t, opp} == {sr.get("top"), sr.get("other")}), None)
        n_ = sum(1 for q in x.save["games"] if {q["home"], q["away"]} == {t, opp})
        rnd = (f"the {sr_['name']}" if sr_ and sr_.get("name") else
               "the World Series" if lg_(t) != lg_(opp) else f"the {al}{'CS' if n_ >= 6 else 'DS'}" if al else
               "the next round")
        opts = (f"Game 1 of {rnd} is {when}, {'at home against' if home else 'at'} the {O}.",
                f"Next for the {T}: the {O} in {rnd}, starting {when}{' at home' if home else ''}.",
                f"The {T} open {rnd} against the {O} on {when}.")
        return opts[v % len(opts)]
    if not ng["played"]:
        home = ng["home"] == t
        opts = (f"The {T} {'host' if home else 'visit'} the {O} on {when}.",
                f"On {when}, the {T} {'are home against' if home else 'play at'} the {O}." if home else
                f"On {when}, the {T} visit the {O}.",
                f"Next up for the {T}: the {O} at home on {when}." if home else
                f"Next up for the {T}: a trip to {x.db.city(opp)} on {when}." if not shared else
                f"Next up for the {T}: a trip to face the {O} on {when}.",
                f"The {T} have the {O} in town on {when}." if home else
                f"The {T} head to {x.db.city(opp)} to face the {O} on {when}." if not shared else
                f"The {T} head out to face the {O} on {when}.",
                f"The {T} are back at it on {when}, home against the {O}." if home else
                f"The {T} are back at it on {when}, at the {O}.")
        return opts[v % len(opts)]
    mine, theirs = (ng["hr"], ng["ar"]) if ng["home"] == t else (ng["ar"], ng["hr"])
    sc = f"{max(mine, theirs)}-{min(mine, theirs)}"
    won = mine > theirs
    opts = (f"Next time out, the {T} {'beat' if won else 'lost to'} the {O} {sc} on {when}.",
            f"On {when}, the {T} {'beat' if won else 'lost to'} the {O}, {sc}.",
            f"The {T} followed with {an(sc)} {sc} win over the {O} on {when}." if won else
            f"The {T} dropped their next game to the {O}, {sc}, on {when}.",
            f"The {T} {'took one from' if won else 'dropped one to'} the {O} on {when}, {sc}.",
            f"The {T} {'won' if won else 'lost'} their next one, {sc} {'over' if won else 'to'} the {O} on {when}.")
    return opts[v % len(opts)]


def game_articles(x, c):
    """A story for each day's game of the day, every walk-off, comeback, extra-inning game and no-hitter, your
    club's games and every postseason game, from the last week of recaps. [(article..., recap)]"""
    out = []
    post = c["postseason"]
    series = c["series_all"]
    told = {id(s["game"]) for s in c["stories"] if s.get("game") is not None}  # (a game with a headline of its own)
    for d, rcs in c["days"]:
        for rc in rcs:
            g = rc["game"]
            notable = rc["gotd"] or rc["mine"] or rc["weight"] >= 2.0 or post or id(g) in told
            if not notable:
                continue
            win, lose = rc["win"], rc["lose"]
            seed = f"{g['day']}{g['home']}{g['away']}"
            dateline = DATELINES.get(x.db.city(g["home"]), x.db.city(g["home"]).upper())
            blocks = [("line", g)]
            sentences = re.split(r"(?<!\bSt)(?<!\b[A-Z])\. ", rc["body"])  # (not "St. Louis", "J. C.")
            first = sentences[0].rstrip(".") + "."
            here = f"at {x.db.city(g['home'])}"  # (the dateline's said where)
            first = re.sub(rf"\b{re.escape(here)}\b", "on the road", first)
            first = re.sub(rf"^{re.escape(cap(here))}\b", "On the road", first)
            flow = game_flow(x, g, seed)
            # (the recap's how-they-came-back is in the story already when it's told from the line score)
            box_ = c.get("box", {}).get(N.game_key(g))
            told_end = bool(box_) and any(kp["kind"] == "walkoff" for kp in key_plays(x, box_, g, win, lose))
            rest = ". ".join(z for z in sentences[1:]
                             if (not flow or ("before coming back" not in z and "came back" not in z)) and
                             not (told_end and (z.rstrip(".").endswith((" won it", " ended it")) or
                                                "drove in the winning run" in z))).strip()
            blocks.append(("p", f"{dateline} -- {first}"))
            if flow:
                blocks.append(("p", flow))
            box = c.get("box", {}).get(N.game_key(g))
            star = None
            if box:
                paras, star = box_paragraphs(x, box, win, lose, seed, g)
                blocks += [("p", t) for t in paras]
            if rest.startswith("They "):  # (the sentence that named the club was left out: the next "The Cubs ..." has it)
                named_ = re.search(rf"\. The ({re.escape(x.club(win))}|{re.escape(x.club(lose))}) ", rest)
                if named_:
                    rest = f"The {named_.group(1)} " + rest[5:]
            if rest:
                blocks.append(("p", rest if rest.endswith(".") else rest + "."))
            if post:
                sr = next((s for s in series if any(sg is g or (sg["day"] == g["day"] and sg["home"] == g["home"])
                                                    for sg in s["games"])), None)
                if sr:
                    need = sr["best"] // 2 + 1
                    ww, lw = sr["wins"].get(win, 0), sr["wins"].get(lose, 0)
                    n = sum(1 for sg in sr["games"] if sg["played"] and sg["day"] <= g["day"])
                    nxt = next((sg for sg in sr["games"] if not sg["played"]), None)
                    if sr["winner"]:
                        pass  # (the series story says it)
                    elif lw == need - 1 and ww == need - 1:
                        blocks.append(("p", f"It all comes down to Game {n + 1}" +
                                       (f" on {N.day(nxt['day']).strftime('%A')}." if nxt else ".")))
                    elif ww == need - 1:
                        blocks.append(("p", f"The {x.club(win)} can close it out in Game {n + 1}" +
                                       (f" on {N.day(nxt['day']).strftime('%A')}" if nxt else "") +
                                       f"; the {x.club(lose)} are one loss from elimination."))
                    elif lw == need - 1:
                        blocks.append(("p", f"The {x.club(lose)} still need one more win; the {x.club(win)} stay alive."))
            # what makes up for a box score: each club's best this season
            ctx = []
            for t in ((win, lose) if not box else ()):
                hb, hp = club_leaders(x, t)
                bits = []
                if hb and x.short_line(hb):
                    bits.append(f"{x.name(hb)} ({x.short_line(hb)})")
                if hp and x.short_line(hp):
                    bits.append(f"{x.name(hp)} ({x.short_line(hp)})")
                if bits:
                    both = " and ".join(bits)
                    opts = [f"{cap(x.poss(t))} season so far: {both}.",
                            f"Leading the way for the {x.club(t)} this season: {both}.",
                            f"{cap(x.poss(t))} best this season: {both}.",
                            f"Carrying the {x.club(t)} so far: {both}.",
                            f"The {x.club(t)} lean on {both}.",
                            f"The {x.club(t)} have gotten the most from {both}."]
                    i_ = (zlib.crc32(f"{seed}cx".encode()) + 2 * len(ctx)) % len(opts)
                    ctx.append(opts[i_])
            if ctx:
                blocks.append(("h", "Around the clubs"))
                blocks.append(("p", " ".join(ctx)))
            v0 = zlib.crc32(f"{seed}nx".encode()) % 3
            ups = [u for u in (next_line(x, t, g, v0 + i) for i, t in enumerate((win, lose))) if u]
            if ups:  # (the same game next for both, in a series: once)
                ng_w, ng_l = next_game(x, win, g["day"]), next_game(x, lose, g["day"])
                blocks.append(("h", "Next" if (ng_w or ng_l or {}).get("played") else "Up next"))
                if len(ups) == 2 and ng_w is ng_l and ng_w and not ng_w["played"] and \
                        (ng_w["home"], ng_w["away"]) == (g["home"], g["away"]):
                    d_ = N.day(ng_w["day"])
                    wd = d_.strftime("%A")
                    ups = [pick(seed + "sc", f"The series continues on {wd}.", f"The teams meet again on {wd}.",
                                f"The two play again on {wd}.", f"They'll be back at it on {wd}.",
                                f"The series resumes {wd}.", f"Next meeting: {wd}.")]
                elif len(ups) == 2 and ng_w is ng_l:
                    ups = ups[:1]
                elif len(ups) == 2 and ng_w and ng_l and ng_w["day"] == ng_l["day"]:
                    wd = N.day(ng_w["day"]).strftime("%A")  # (both on the same day: the day said once)
                    ups[1] = ups[1].replace(f"On {wd}, the ", "The ").replace(f" on {wd}.", " the same day.") \
                        .replace(f" on {wd}, ", " the same day, ")
                blocks.append(("p", " ".join(ups)))
            players = []
            if box:
                blocks.append(("box", box))
                players = [r[0] for rows in list(box["bat"].values()) + list(box["pit"].values()) for r in rows]
            dek = pick(seed + "dk", f"Star of the game: {x.name(star)}.", f"Player of the game: {x.name(star)}.",
                       f"{x.name(star)} led the way.", f"{x.name(star)} stood out.",
                       f"{x.name(star)} was the star.") if star else \
                pick(seed + "dk", f"{N.day(g['day']).strftime('%A')} in {x.db.city(g['home'])}.",
                     f"From {x.db.city(g['home'])}, {N.day(g['day']).strftime('%A')}.",
                     f"How the {x.club(win)} won it.", f"The {x.club(lose)} fall to the {x.club(win)}.",
                     f"The {x.club(win)} take one from the {x.club(lose)}.",
                     f"Game story from {x.db.city(g['home'])}.", f"Inside the {x.club(win)} win.")
            out.append(("Game story", rc["head"], dek, g["day"], [win, lose], players, blocks, rc))
    return out


def walkoff_articles(x, c):
    """Every walk-off of a club's season, in order, for the clubs with three or more (and yours with two)"""
    if c["postseason"]:
        return []
    clubs = set(x.rec)
    games = sorted((g for g in x.save["games"] if g["played"] and g["home"] in clubs and g["away"] in clubs),
                   key=lambda g: g["day"])
    walk = collections.defaultdict(list)
    for g in games:
        line = g.get("hline") or []
        if g["hr"] > g["ar"] and (g["innings"] > 9 or sum(line) == g["hr"] and sum(line[:8]) <= g["ar"]):
            walk[g["home"]].append(g)
    out = []
    if not walk:
        return out
    top = max(len(v) for v in walk.values())
    user = c["user"]
    for t, gs in walk.items():
        if not (len(gs) >= 3 and len(gs) >= top - 1 or t == user and len(gs) >= 2):
            continue
        items, told_ = [], []

        def tell(sd_, *opts):  # (not a line this list has already)
            told_.append(pick(sd_, *([o for o in opts if o not in told_] or opts)))
            return told_[-1]

        said_ = set()

        def pick(sd, *opts):  # (the list's lines once each, while there are others)
            n_ = zlib.crc32(str(sd).encode())
            order = [opts[(n_ + j) % len(opts)] for j in range(len(opts))]
            o_ = next((z for z in order if z not in said_), order[0])
            said_.add(o_)
            return o_
        for i, g in enumerate(gs):  # (first to last: No. 1 at the top)
            d = N.day(g["day"])
            cb = N._comeback(g, t)
            down = cb[0] if cb and cb[0] >= 2 else 0
            inn = g["innings"]
            opp = x.club(g["away"])
            sd = f"{g['day']}{t}wo"
            if down and inn > 9:
                blurb = tell(sd, f"Rallied from {N._num(down)} runs down, then won it in the {inning(inn)}.",
                             f"Erased {an(N._num(down))} {N._num(down)}-run deficit and walked off in the {inning(inn)}.",
                             f"Came back from {N._num(down)} down and ended it in the {inning(inn)}.",
                             f"Down {N._num(down)}, they stormed back and won it in the {inning(inn)}.",
                             f"Trailed by {N._num(down)}, then walked off in the {inning(inn)}.",
                             f"{cap(an(N._num(down)))} {N._num(down)}-run hole, and a walk-off in the {inning(inn)}.")
            elif down:
                blurb = tell(sd, f"Rallied from {N._num(down)} runs down to walk it off.",
                             f"Erased {an(N._num(down))} {N._num(down)}-run deficit against the {opp}.",
                             f"Down {N._num(down)}, they came all the way back.",
                             f"Trailed the {opp} by {N._num(down)} and won anyway.",
                             f"{cap(an(N._num(down)))} {N._num(down)}-run comeback, capped by a walk-off.",
                             f"Wiped out {an(N._num(down))} {N._num(down)}-run hole and won it in their last at-bat.")
            elif inn > 9:
                blurb = tell(sd, f"Won it in the {inning(inn)}.", f"Extra innings, settled in the {inning(inn)}.",
                             f"Walked off in the {inning(inn)} after a long game.",
                             f"Outlasted the {opp}, ending it in the {inning(inn)}.",
                             f"It took {inn} innings, but they got it.",
                             f"Bonus baseball, and a walk-off in the {inning(inn)}.")
            elif g["ar"] == 0:
                blurb = tell(sd, "A shutout, finished with a walk-off.", f"Scoreless until the end, then the winning run.",
                             "Nothing on the board until the winning run crossed.", "Zeros all game, then a walk-off.",
                             f"The {opp} were shut out, and the last run ended it.", "One run was enough, and it came last.",
                             "A pitchers' duel, decided in the last at-bat.")
            else:
                blurb = tell(sd, "Won it in the last at-bat.", "A last-inning winner.", "Walked it off in the ninth."
                             if inn == 9 else "Walked it off.", f"Ended it on their final chance against the {opp}.",
                             f"Sent the {opp} home losers.", "A one-run win, decided in the final at-bat."
                             if g["hr"] - g["ar"] == 1 else "The winning runs came in their final at-bat.",
                             f"Beat the {opp} in the last at-bat.")
            bx_ = (c.get("box") or {}).get(N.game_key(g))
            kp_ = [k_ for k_ in key_plays(x, bx_, g, t, g["away"]) if k_["kind"] == "walkoff"] if bx_ else []
            if kp_:  # (the Launcher saw it: who won it, and how)
                m_ = kp_[0]["m"]
                w_ = kp_[0]["words"]
                hit_ = (f"{x.name(m_['batter'])}'s {w_} won it" if w_ else f"{x.name(m_['batter'])} drove in the winner")
                blurb = (blurb.rstrip(".") + f"; {hit_[0].lower() + hit_[1:] if hit_.startswith(('RBI',)) else hit_}."
                         if len(blurb) < 45 else f"{hit_}" + (f" in the {inning(inn)}." if inn > 9 else "."))
            items.append((f"{i + 1}. {N.AP_MONTHS[d.month - 1]} {d.day}: {x.club(t)} {g['hr']}, {opp} {g['ar']}"
                          + (f" ({inn} innings)" if inn > 9 else ""), blurb))
        lead = len(gs) == top and sum(1 for v in walk.values() if len(v) == top) == 1
        head = (f"{x.club(t)} lead the majors with {len(gs)} walk-off wins" if lead else
                f"Every {x.club(t)} walk-off this season")
        blocks = [("p", pick(t, f"The {x.full(t)} have won {N._num(len(gs))} games in their last at-bat this season" +
                             (", the most in baseball." if lead else "."),
                             ("Twice" if len(gs) == 2 else f"{cap(N._num(len(gs)))} times") +
                             f" this season, the {x.full(t)} have walked off a winner" +
                             (", more than any other club." if lead else "."),
                             f"The {x.full(t)} have {N._num(len(gs))} walk-off wins this season" +
                             (", tops in the majors." if lead else "."),
                             f"Walk-offs are becoming a habit for the {x.full(t)}: {N._num(len(gs))} this season" +
                             (", the most of any club." if lead else "."),
                             f"No lead is safe in their park: the {x.full(t)} have walked off {N._num(len(gs))} times" +
                             (", more than anyone." if lead else "."),
                             f"{cap(N._num(len(gs)))} times this season the {x.full(t)} have won it in their final at-bat" +
                             (", leading the majors." if lead else "."))),
                  ("ol", items)]
        score = N.WEIGHTS["streak"] * (0.6 + 0.1 * len(gs)) * (1 if lead or t == user else 0.4)
        dek = pick(f"{t}wd", "Every one, in order.", "The last swings, one by one.",
                   "How each one ended, from the first to the latest.",
                   "Each walk-off, game by game.", "The full list, oldest first.", "From the first to the latest, each final swing.")
        out.append((("Walk-offs", head, dek, gs[-1]["day"], [t], [], blocks), head,
                    f"The {x.club(t)} have {N._num(len(gs))} walk-off wins this season.", score))
    return out


# ---- the season's end -------------------------------------------------------------------------------------------
def standout(x, k, pit, plus):
    """A line for an outstanding season (150 or better): where it ranks among his league's starters, relievers or
    hitters; "" otherwise"""
    if plus is None or plus < 150:
        return ""
    st = x.stats["pit" if pit else "bat"][k]
    lg = int(x.db.teams.get(x.org(st.team), {}).get(4, 0))
    lgn = ("AL", "NL")[lg]
    games = x.stats.get("games", {})
    same = lambda s2: int(x.db.teams.get(s2.team, {}).get(4, -1)) == lg
    if pit:
        role = x.role(k)[0]
        group = "relievers" if role == "RP" else "starters"
        pool = {q: s2 for q, s2 in x.stats["pit"].items() if same(s2) and x.role(q)[0] == role and
                s2.get("outs", 0) >= (0.5 if role == "RP" else 1.0) * games.get(s2.team, 60)}
        if k not in pool:
            return ""
        era = lambda s2: 27 * s2["er"] / s2["outs"]
        rank = 1 + sum(1 for q, s2 in pool.items() if q != k and era(s2) < era(st))
        what = f"{'the lowest ERA' if rank == 1 else inning(rank) + '-lowest ERA'} among {lgn} {group}"
        return pick(f"{k}so", f"One of the best {group[:-1]}s in the league: {what}.",
                    f"Few pitched better anywhere; he had {what}.",
                    f"That's an elite season, {what}.",
                    f"He was among the very best: {what}.", f"An elite year on the mound: {what}.",
                    f"Few anywhere could match it: {what}.") if rank <= 5 else \
            pick(f"{k}so", "An outstanding season by any measure.", "Elite numbers, in any role.",
                 "Few pitchers anywhere were better.", "It was a dominant year.",
                 "He was as good as anyone on the mound.", "A standout year, any way you measure it.")
    pool = {q: s2 for q, s2 in x.stats["bat"].items() if same(s2) and s2.get("ab", 0) >= 2.7 * games.get(s2.team, 60)}
    if k not in pool:
        return pick(f"{k}so", "An outstanding season at the plate.", "Elite numbers at the plate.",
                    "He was one of the most dangerous hitters around.", "A monster year with the bat.",
                    "Few hitters anywhere were better.", "Pitchers had no answer for him all year.")
    ops = lambda s2: N.obp(s2) + N.slg(s2)
    rank = 1 + sum(1 for q, s2 in pool.items() if q != k and ops(s2) > ops(st))
    what = f"{'the best OPS' if rank == 1 else inning(rank) + '-best OPS'} in the {lgn}"
    return pick(f"{k}so", f"One of the best hitters in the league: {what}.", f"He had {what}, an elite season.",
                f"Few hitters were better; he had {what}.", f"He finished with {what}.",
                f"An elite year at the plate: {what}.", f"Pitchers had few answers for him: {what}.") \
        if rank <= 5 else pick(f"{k}so", "An outstanding season at the plate.", "A monster year with the bat.",
                               "He was one of the most dangerous hitters around.",
                               "Elite numbers at the plate.", "Few hitters anywhere were better.",
                               "Pitchers had no answer for him all year.")


def report_grade(plus):
    return next(g for x, g in REPORT_GRADES if plus >= x)


def projected_contract(v, age, now=0):
    """(years, a season's pay) for a free agent: what his value and age say he'd get, against what he makes now"""
    pay = 1_000_000 + 11_000_000 * max(0.0, v) ** 1.6
    if now:
        pay = 0.5 * pay + 0.5 * now
    pay *= 0.6 if age >= 38 else 0.8 if age >= 35 else 1.0
    years = 1 if age >= 35 else 2 if age >= 33 else 3 if age >= 31 or v < 0.6 else 4 if v < 1.0 else 5
    return years, round(pay / 250_000) * 250_000


NEED_TITLES = {"C": "Catcher", "1B": "First base", "2B": "Second base", "3B": "Third base", "SS": "Shortstop",
               "LF": "Left field", "CF": "Center field", "RF": "Right field", "SP": "Starting pitching",
               "LSP": "A lefty starter", "CL": "Closer", "RP": "Bullpen", "LRP": "A lefty reliever"}
PLURALS = {"C": "catchers", "1B": "first basemen", "2B": "second basemen", "3B": "third basemen", "SS": "shortstops",
           "LF": "left fielders", "CF": "center fielders", "RF": "right fielders"}


def era_word(ep):
    """an ERA+ in a word: "dominant" ... "one of the league's worst" """
    return ("dominant" if ep >= 160 else "outstanding" if ep >= 130 else "excellent" if ep >= 115 else
            "solid" if ep >= 105 else "about average" if ep >= 95 else "a little below average" if ep >= 85 else
            "poor" if ep >= 70 else "one of the league's worst")


def runs_vs_league(ep):
    """ERA+ 74 -> "posted a 74 ERA+" (the number itself, not a percent of the league)"""
    return f"posted {an(ep)} {ep} ERA+"


def need_lines(x, t, needs, leaving, retiring, norm, cn=None):
    """A line a need, in words more than numbers: how the club did there against the league (hitting "30% below
    league average", a bullpen "dominant") and why it's a need (a player who can leave or retire, the regular who
    dragged it down, no lefty, the ratings for next year) [(title, text)]"""
    out = []
    mine = lambda role: [(k, st) for k, st in x.stats["bat" if role in PLURALS else "pit"].items()
                         if st.team == x.org(t) and x.role(k)[0] == role]
    The = f"The {x.club(t)}"
    said_of = set()  # (the outfield as a whole: said once)
    cn = cn or x.cn

    def on_ratings(role, seed):
        """why it's a need when the season doesn't say: the best he has there next year, by the ratings"""
        roster = cn["roster_of"].get(x.org(t), [])
        mates = [k for k in roster if x.role(k)[0] == role]
        if not mates and role in ("LF", "CF", "RF"):
            mates = [k for k in roster if x.role(k)[0] in ("LF", "CF", "RF")]
        if not mates:
            return pick(seed + "q", "no one's lined up to play there next year.",
                        "nobody on the roster is set to take it over.", "there's no obvious answer in-house.",
                        "the cupboard is bare there.",
                        "the farm system has no one ready.", "they'll have to look outside the organization.")
        k = max(mates, key=x.value)
        if role in ("SP", "RP"):  # (an arm: not "an everyday player")
            job = "a rotation spot" if role == "SP" else "the late innings"
            return pick(seed + "q", f"{x.name(k)}, the best they have for {job} next year, doesn't grade out well.",
                        f"{x.name(k)}, next in line for {job}, isn't a sure thing in the scouts' eyes.",
                        f"the best in-house option for {job} is {x.name(k)}, and the scouts aren't sold.",
                        f"{x.name(k)} is next in line for {job}, and the scouts have doubts.",
                        f"{job} would fall to {x.name(k)}, who grades out as depth.",
                        f"{x.name(k)} is the fallback for {job}, and he's no sure thing.")
        return pick(seed + "q", f"{x.name(k)}, the best they have there for next year, rates below most clubs' "
                                "starters.",
                    f"{x.name(k)}, next in line, isn't an everyday player in the scouts' eyes.",
                    f"there's no sure starter for next year; {x.name(k)} is next in line.",
                    f"{x.name(k)} is next in line there, and the scouts don't see a regular.",
                    f"the job would fall to {x.name(k)}, who grades out as a part-timer.",
                    f"{x.name(k)} is the fallback, and he's no sure thing.")

    def off(k, leaving=False):
        """ ", coming off a career year" / ", in an off year by his standards" / "" (leaving: after a sentence about
        his free agency, "after a down year")"""
        c = x.career(k)
        kind = c and c["kind"]
        if kind in ("best", "career year"):
            return pick(f"{k}o", ", coming off a career year", ", after the best season of his career"
                        if kind == "best" else ", after a career year",
                        ", off the best year he's had", ", fresh off a career year", ", after a season he'll be hard-pressed to top",
                        ", on the heels of a career year")
        if kind in ("down", "worst") and leaving:
            return pick(f"{k}o", ", after an off year by his standards", ", coming off a down year",
                        ", after a season below his standards", ", after a year he'd rather forget", ", off a down season")
        if kind in ("down", "worst"):
            return pick(f"{k}o", ", in an off year by his standards", ", well off his usual numbers",
                        ", in a down year", ", in a season below his standards", ", in a year he'd rather forget")
        return ""

    def join(first, second, strong):
        """the two parts: "..., but ..." after a strength, two sentences otherwise"""
        if not second:
            return first + ("" if first.endswith(".") else ".")
        if strong and not first.endswith("."):
            return f"{first}, but {second[0].lower() + second[1:] if not second.startswith(tuple('ABCDEFGHIJKLMNOPQRSTUVWXYZ')) or second.split()[0] in ('There', 'No', 'Nobody', 'Most', 'Keeping', 'The', 'Their', 'It', 'Nothing', 'Next', 'Whoever', 'Even', 'Only') else second}"
        return (first if first.endswith(".") else first + ".") + " " + cap(second)
    for r in needs:
        seed = f"{t}{r}"
        role = {"LSP": "SP", "LRP": "RP", "CL": "RP"}.get(r, r)
        gone = [z for z in leaving if x.role(z["player"])[0] == role and
                (r != "CL" or x.role(z["player"])[2]) and (r not in ("LSP", "LRP") or z.get("hand") == "L")]
        old = [z for z in retiring if x.role(z["player"])[0] == role]
        first, second, strong = "", "", False
        if r in PLURALS:
            players = mine(r)
            pl = PLURALS[r]
            if r in ("LF", "CF", "RF") and sum(st.get("ab", 0) for _, st in players) < 60:
                players = [z for o in ("LF", "CF", "RF") for z in mine(o)]
                pl = "outfielders"
            group = collections.Counter()
            for k, st in players:
                group.update(st)
            games = x.stats.get("games", {}).get(x.org(t), 0) or 1
            plus = N.ops_plus(group, norm) if group.get("ab", 0) >= 1.5 * games else None
            reg = max(players, key=lambda z: z[1].get("ab", 0))[0] if players else None
            kp = N.ops_plus(x.stats["bat"][reg], norm) if reg is not None else None
            again = pl == "outfielders" and "of" in said_of
            if pl == "outfielders":
                said_of.add("of")
            if plus is None:
                pos = ROLE_WORDS.get(r, r)
                first = pick(seed, f"Nobody on the roster is a natural {pos}.", f"There's no real {pos} on the roster.",
                             f"They never had a regular {pos}.",
                             f"They don't have a natural {pos} on the roster.", f"They've been patching the {pos} job all year.",
                             f"No one on the roster is really {an(pos)} {pos}.")
            else:
                d = abs(plus - 100)
                strong = plus >= 105
                if again:
                    first = f"The outfield as a whole was {'below' if plus < 100 else 'above'} average at the plate"
                elif plus <= 95:
                    first = pick(seed, f"Their {pl} combined for {an(plus)} {plus} OPS+.",
                                 f"{The} got {an(plus)} {plus} OPS+ out of their {pl}.",
                                 f"Their {pl} were {'well ' if d >= 15 else ''}below average at the plate, "
                                 f"{an(plus)} {plus} OPS+.",
                                 f"It was one of their weak spots: {an(plus)} {plus} OPS+.",
                                 f"Their {pl} didn't hit much: {an(plus)} {plus} OPS+.")
                elif plus < 105:
                    first = pick(seed, f"Their {pl} were about league average at the plate.",
                                 "The position was close to average for them.",
                                 f"Their {pl} hit about like the league did.",
                                 "Middle of the pack at the plate this year.",
                                 f"Their {pl} were about average: not a hole, not a strength.",
                                 "Nothing special there, but nothing to panic about.")
                else:
                    first = pick(seed, f"Their {pl} combined for {an(plus)} {plus} OPS+",
                                 f"It was a strength this year, {an(plus)} {plus} OPS+",
                                 f"Their {pl} were {'among the best in the league' if d >= 30 else 'better than most'}",
                                 f"Their {pl} gave them {an(plus)} {plus} OPS+",
                                 f"They got plenty from their {pl}, {an(plus)} {plus} OPS+",
                                 f"It was one of their best spots, {an(plus)} {plus} OPS+")
            if gone:
                k = gone[0]["player"]
                is_reg = k == reg
                second = (pick(seed + "g", f"{x.name(k)}, who drove much of that, {fa_words(k)}.",
                               f"{x.name(k)}, the main reason, is headed for free agency.",
                               f"Keeping {x.name(k)}, who {fa_words(k)}, is the question.",
                               f"Most of that was {x.name(k)}, and he {fa_words(k)}.",
                               f"The big bat there, {x.name(k)}, can leave this winter.",
                               f"{x.name(k)} carried the load, and he {fa_words(k)}.") if strong and is_reg else
                          pick(seed + "g", f"{x.name(k)}, the regular there, {fa_words(k)}.",
                               f"{x.name(k)}, who played the most there, can leave as a free agent.",
                               f"{x.name(k)} ({x.short_line(k)}) is headed for free agency." if x.short_line(k)
                               else f"{x.name(k)} is headed for free agency.",
                               f"The regular, {x.name(k)}, could walk this winter.",
                               f"{x.name(k)} held the spot this season, but his contract is up.") if is_reg else
                          f"{x.name(k)} {fa_words(k)}.")
            elif old:
                second = pick(seed + "o", f"{x.name(old[0]['player'])} is {old[0]['age']} and could retire.",
                              f"And {x.name(old[0]['player'])}, {old[0]['age']}, may not be back.",
                              f"{x.name(old[0]['player'])} turns {old[0]['age'] + 1} next year; retirement is possible.",
                              f"At {old[0]['age']}, {x.name(old[0]['player'])} may be nearing the end.",
                              f"{x.name(old[0]['player'])} is {old[0]['age']}, and his future is up in the air.",
                              f"Time may be running out for {x.name(old[0]['player'])}, who is {old[0]['age']}.")
            elif plus is not None and plus <= 95 and reg is not None and kp is not None:
                n = x.name(reg)
                second = (pick(seed + "r", f"{n} got most of the at-bats and struggled{off(reg)}, dragging the number "
                                           "down.",
                               f"Most of that falls on {n}, who never got going at the plate{off(reg)}.",
                               f"{n} played the most there and didn't hit{off(reg)}; an upgrade would help.",
                               f"{n}, the regular, didn't produce{off(reg)}.",
                               f"The job was mostly {n}'s, and he didn't hit{off(reg)}.",
                               f"{n} got the bulk of the playing time and came up short{off(reg)}.")
                          if kp <= 85 else
                          (pick(seed + "r", f"{n}, the regular, was below average himself; they could use an upgrade.",
                                f"{n} held the job without doing much with it.",
                                f"{n} was the regular and a little short of what they need.",
                                f"{n} had the job but not the numbers to go with it.",
                                f"{n} played every day and was a little below average.",
                                f"They could do better than {n}, who was a bit below average.") if pl != "outfielders" else
                           pick(seed + "r", f"{n}, who got the most outfield at-bats, was a bit below average himself.",
                                f"Even {n}, the outfielder who played the most, was a little short at the plate.",
                                f"{n}, the outfielder who played the most, was a little below average himself.",
                                f"The outfielder with the most at-bats, {n}, was a bit short too.",
                                f"{n} got the most outfield playing time and was slightly below average.",
                                f"Even their busiest outfielder, {n}, came up a little short at the plate.")))
            elif plus is not None or again:
                second = on_ratings(r, seed)
        else:
            players = mine(role)
            if r == "CL":
                closers = sorted(players, key=lambda z: -z[1].get("sv", 0))
                if gone:
                    k = gone[0]["player"]
                    sv = x.stats["pit"].get(k, {}).get("sv", 0)
                    first = pick(seed, f"{x.name(k)} saved {sv} games and {fa_words(k)}.",
                                 f"Their closer, {x.name(k)}, is headed for free agency.",
                                 f"{x.name(k)} ({sv} saves) can leave this winter.",
                                 f"Their closer can test the market: {x.name(k)} saved {sv} games and {fa_words(k)}.",
                                 f"{x.name(k)}, who saved {sv}, {fa_words(k)}.",
                                 f"The closer's job is open: {x.name(k)} ({sv} saves) {fa_words(k)}.")
                elif closers and closers[0][1].get("sv", 0) >= 10:
                    k, st = closers[0]
                    ep = N.era_plus(st, norm)
                    first = f"{x.name(k)} saved {st['sv']}"
                    if ep and ep < 100:
                        first += pick(seed, ", but he " + runs_vs_league(ep) + ".", " with an ERA worse than the league's.",
                                      ", though he was shaky doing it.", ", but it was rarely easy.",
                                      ", though few of them were clean.", ", but he made it hard on himself.")
                    else:
                        second = on_ratings("RP", seed)
                        strong = True
                else:
                    most = closers[0][1].get("sv", 0) if closers else 0
                    first = pick(seed, f"Nobody had more than {N._num(most)} save{'s' if most != 1 else ''}.",
                                 f"They never settled on one: their saves leader had {N._num(most)}.",
                                 f"No one held the job; {N._num(most)} save{'s' if most != 1 else ''} led the club.",
                                 f"Saves were spread around; no one had more than {N._num(most)}.",
                                 f"The ninth was by committee, and the leader had {N._num(most)} save{'s' if most != 1 else ''}.",
                                 "The closer's job never had an owner.")
            elif r in ("LSP", "LRP"):
                lefties = [k for k, _ in players if x.role(k)[1] == "L"]
                where = "rotation" if r == "LSP" else "bullpen"
                if gone:
                    first = f"{x.name(gone[0]['player'])} is the lefty in the {where}, and he {fa_words(gone[0]['player'])}."
                elif not lefties:
                    first = pick(seed, f"There isn't a left-hander in the {where}.",
                                 f"Every arm in the {where} throws right-handed.",
                                 f"They didn't have a lefty in the {where} all year.",
                                 f"The {where} has no left-hander.", f"Not one left-hander in the {where}.",
                                 f"They need a lefty in the {where}.")
                else:
                    first = f"{x.name(lefties[0])} is the only lefty in the {where}."
            else:
                group = collections.Counter()
                for k, st in players:
                    group.update(st)
                ep = N.era_plus(group, norm) if group.get("outs") else None
                what = "rotation" if r == "SP" else "bullpen"
                who = "starters" if r == "SP" else "relievers"
                if ep is not None:
                    word = era_word(ep)
                    strong = ep >= 105
                    if strong:
                        first = pick(seed, f"The {what} was {word} this year",
                                     f"Their {who} were {word}, and it showed",
                                     f"The {what} was {word}; it " + runs_vs_league(ep),
                                     f"The {what} was {word}, a real strength",
                                     f"It was a good year for the {what}",
                                     f"Their {who} were {word} all year")
                    else:
                        first = pick(seed, f"The {what} was {word}: it {runs_vs_league(ep)}.",
                                     f"Their {who} {runs_vs_league(ep)}.",
                                     f"It was {'a weak spot' if ep < 90 else 'nothing special'}: the {what} "
                                     f"{runs_vs_league(ep)}.",
                                     f"Their {who} were {word}: they {runs_vs_league(ep)}.",
                                     f"The {what} {runs_vs_league(ep)}, and it showed.")
                if r == "SP" and players and not gone:
                    good = sum(1 for k, st in players if (N.era_plus(st, norm) or 0) >= 100 and st.get("outs", 0) >= 60)
                    if good <= 2:
                        second = pick(seed + "n", f"Only {N._num(good)} of their starters beat the league's ERA." if good else
                                      "None of their starters beat the league's ERA.",
                                      f"Past the top {N._num(good)}, the rotation thins out." if good else
                                      "The rotation needs help from top to bottom.",
                                      f"They need more than {N._num(good)} reliable starter{'s' if good != 1 else ''}." if good else
                                      "They need a starter they can count on.",
                                      "Depth is the problem: the back of the rotation struggled.",
                                      f"The rotation is thin after the top {N._num(good)}." if good else "The rotation is thin from top to bottom.",
                                      "They need another starter they can trust.")
                if gone:
                    k = gone[0]["player"]
                    second = pick(seed + "g", f"{x.name(k)} ({x.short_line(k)}) {fa_words(k)}."
                                  if x.short_line(k) else f"{x.name(k)} {fa_words(k)}.",
                                  f"{x.name(k)} is headed for free agency.",
                                  f"{x.name(k)}, one of its best arms, can leave this winter." if strong else
                                  f"{x.name(k)} can leave this winter.",
                                  f"Their top arm, {x.name(k)}, {fa_words(k)}." if strong else
                                  f"{x.name(k)} {fa_words(k)}.",
                                  f"{x.name(k)} could be gone this winter.",
                                  f"{x.name(k)} can test the market this winter.")
                elif old:
                    second = f"{x.name(old[0]['player'])} is {old[0]['age']} and could retire."
                elif strong:
                    second = on_ratings(role, seed)
        if gone:  # (the one who can leave: his season against his career, at the end of his sentence)
            k, clause = gone[0]["player"], off(gone[0]["player"], leaving=True)
            ends = (fa_words(k) + ".", "free agency.", "this winter.")
            if clause and second and x.name(k) in second and second.endswith(ends):
                second = second[:-1] + clause + "."
            elif clause and first and x.name(k) in first and first.endswith(ends):
                first = first[:-1] + clause + "."
        text = join(first, second, strong) if first else cap(second)
        out.append((NEED_TITLES.get(r, r), text))
    return out


LEAGUE_NAMES = ("American League", "National League")
PRIZES = {"MVP": "Most Valuable Player", "Cy Young": "Cy Young Award", "Rookie": "Rookie of the Year"}
BAT_CATS = (("ops", "OPS"), ("hr", "home runs"), ("rbi", "RBI"), ("avg", "batting average"), ("r", "runs"),
            ("sb", "stolen bases"))
PIT_CATS = (("era", "ERA"), ("w", "wins"), ("so", "strikeouts"), ("sv", "saves"))


def league_ranks(x, k, pit):
    """Where his numbers rank among his league's qualified players: [(label, rank)], the best first"""
    lg = int(x.db.teams.get(x.org(x.stats["pit" if pit else "bat"][k].team), {}).get(4, 0))
    games = x.stats.get("games", {})
    table = x.stats["pit" if pit else "bat"]
    same = lambda st: int(x.db.teams.get(st.team, {}).get(4, -1)) == lg
    if pit:
        pool = {q: st for q, st in table.items() if same(st) and (st.get("outs", 0) >= games.get(st.team, 0)
                                                                    or st.get("sv", 0) >= 5)}
        val = {"era": lambda st: -27 * st["er"] / st["outs"] if st.get("outs", 0) >= games.get(st.team, 0) else None,
               "w": lambda st: st.get("w", 0), "so": lambda st: st.get("so", 0),
               "sv": lambda st: st.get("sv", 0) or None}
        cats = PIT_CATS
    else:
        pool = {q: st for q, st in table.items() if same(st) and st.get("ab", 0) >= 2.7 * games.get(st.team, 0)}
        val = {"ops": lambda st: N.obp(st) + N.slg(st), "hr": lambda st: st.get("hr", 0),
               "rbi": lambda st: st.get("rbi", 0), "avg": lambda st: st["h"] / st["ab"],
               "r": lambda st: st.get("r", 0), "sb": lambda st: st.get("sb", 0) or None}
        cats = BAT_CATS
    if k not in pool:
        return []
    out = []
    for key, label in cats:
        mine = val[key](pool[k])
        if mine is None:
            continue
        better = sum(1 for q, st in pool.items() if q != k and val[key](st) is not None and val[key](st) > mine)
        if better < 3:
            out.append((label, better + 1))
    return sorted(out, key=lambda z: z[1])


def ranks_words(ranks):
    """ "led the league in home runs and RBI and was second in batting average" """
    led = [l for l, r in ranks if r == 1]
    rest = [(l, r) for l, r in ranks if r > 1]
    bits = []
    if led:
        bits.append(f"led the league in {listed(led)}")
    by = collections.defaultdict(list)
    for l, r in rest:
        by[r].append(l)
    for r in sorted(by):
        bits.append(f"{'was ' if r == min(by) else ''}{('second', 'third')[r - 2]} in {listed(by[r])}")
    return listed(bits)


def club_season(x, t, c):
    """What his club did: "Kansas City won the AL Central at 50-14 and is in the ALCS" ... """
    t = x.org(t)
    series = [sr for sr in c.get("series_all") or [] if t in (sr["top"], sr["other"])]
    reg = x.save.get("regular")
    final = None
    if reg:
        last = max((g["day"] for g in reg["games"] if g["played"]), default=None)
        final = x.standings_at(last) if last and reg.get("whole", True) else None
        if final is None and x.regular:  # (its backup is from before the season's end: the final records alone)
            of, best = lambda a: int(x.db.teams.get(a, {}).get(5, -1)), {}
            for a in x.playoff:
                if of(a) not in best or x.regular[a][0] > x.regular[best[of(a)]][0]:
                    best[of(a)] = a
            final = {a: dict(w=v[0], l=v[1], text=f"in first in the {N.DIVISIONS[of(a)]}" if best.get(of(a)) == a else "")
                     for a, v in x.regular.items()}
    C = cap(x.city(t))
    rec = f"{final[t]['w']}-{final[t]['l']}" if final and t in final else x.record(t) if not x.post else ""
    if final and t in final:
        if final[t]["text"].startswith("in first"):
            start = f"{C} won the {final[t]['text'][len('in first in the '):]}" + (f" at {rec}" if rec else "")
        elif t in x.playoff:
            start = f"{C} took the wild card" + (f" at {rec}" if rec else "")
        else:
            start = f"{C} missed the postseason" + (f" at {rec}" if rec else "")
    elif x.post:
        start = f"{C} made the postseason" if t in x.playoff else f"{C} missed the postseason"
    else:
        start = f"{C} went {rec}" if rec else ""
    if series:
        sr = series[-1]
        if sr["winner"] == t and sr["name"] == "World Series":
            start += " and won the World Series"
        elif sr["winner"] and sr["winner"] != t:
            start += f", then lost in the {sr['name']}"
        elif sr["winner"] == t:
            start += f" and won the {sr['name']}"
        else:
            start += f" and {'is' if C[0].isupper() and not C.startswith('The') else 'are'} in the {sr['name']}"
    return start + "." if start else ""


def award_articles(x, c):
    """A story for each award winner when the season's over: his season and where it ranked, what his club did,
    his career and contract, and who finished behind him. [(article, head, body, score, prize, league)]"""
    races = c.get("awards") or {}
    if not (x.post and x.stats.get("final") and races):
        return []
    out = []
    first = min((g["day"] for g in x.save["games"]), default=x.today or 0)
    pub = max(0, first - 1)
    for lgi, by in races.items():
        for prize in ("MVP", "Cy Young", "Rookie"):
            rows = by.get(prize) or []
            if not rows:
                continue
            k, t, why = rows[0]
            pit = prize == "Cy Young" or (prize == "Rookie" and k in x.stats["pit"] and k not in x.stats["bat"])
            if prize == "Rookie" and k in x.stats["pit"] and k in x.stats["bat"]:
                pit = x.is_pitcher(k)
            st = x.stats["pit" if pit else "bat"].get(k)
            if not st:
                continue
            lgn, lga = LEAGUE_NAMES[lgi], ("AL", "NL")[lgi]
            seed = f"{x.year}{lgi}{prize}"
            age = x.age(k)
            name, last = x.name(k), x.last(k)
            norm = (c.get("norms") or {}).get((x.year, lgi))
            blocks = []
            title = PRIZES[prize]
            # the lede
            is_ = {"MVP": f"is the {lgn}'s Most Valuable Player", "Cy Young": f"won the {lgn}'s Cy Young Award",
                   "Rookie": f"is the {lgn}'s Rookie of the Year"}[prize]
            lede = pick(seed, f"{name} of the {x.full(t)} {is_}.",
                        f"{name}, the {x.full(t)}' {x.describe(k)}, {is_}." if x.club(t).endswith(("s", "Sox")) else
                        f"{name}, {x.describe(k)} for the {x.full(t)}, {is_}.",
                        f"The {x.full(t)}' {name} {is_}." if x.club(t).endswith(("s", "Sox")) else f"The {x.full(t)} have their man: {name} {is_}.",
                        f"It's official: {name} of the {x.full(t)} {is_}.", f"{name}, of the {x.full(t)}, {is_}.")
            also = [PRIZES[p2] for p2 in ("MVP", "Cy Young", "Rookie") if p2 != prize and (by.get(p2) or [[None]])[0][0] == k]
            if also:
                lede += f" He's also the league's {listed(['Cy Young Award winner' if a2 == 'Cy Young Award' else a2 for a2 in also])}."
            blocks.append(("p", lede))
            # the season
            if pit:
                era = 27 * st["er"] / st["outs"]
                ep = N.era_plus(st, norm)
                closer = st.get("sv", 0) >= 5 and st.get("gs", 0) == 0 and st["outs"] < 2 * x.stats["games"].get(t, 60)
                line = (f"He saved {st['sv']} games with {an(f'{era:.2f}')} {era:.2f} ERA over {ip(st['outs'])} "
                        f"innings, striking out {st['so']}" if closer else
                        f"He went {st['w']}-{st['l']} with {an(f'{era:.2f}')} {era:.2f} ERA over {ip(st['outs'])} "
                        f"innings and struck out {st['so']}")
            else:
                ops = N.obp(st) + N.slg(st)
                ep = N.ops_plus(st, norm)
                line = (f"He hit {N.rate3(st['h'] / st['ab'])} with {st['hr']} home runs, {st['rbi']} RBI and "
                        f"{st.get('r', 0)} runs" + (f", and stole {st['sb']} bases" if st.get("sb", 0) >= 10 else ""))
            ranks = league_ranks(x, k, pit)
            if ranks:
                line += f". He {ranks_words(ranks)}."
            else:
                line += "."
            blocks.append(("h", "The season"))
            blocks.append(("p", line))
            if ep:
                d = abs(ep - 100)
                blocks.append(("p", (pick(seed + "e", f"That's {an(ep)} {ep} OPS+.",
                                          f"He finished with {an(ep)} {ep} OPS+.",
                                          f"Measured against the league, that's {an(ep)} {ep} OPS+.",
                                          f"It adds up to {an(ep)} {ep} OPS+, {era_word(ep)} by any measure.",
                                          f"His OPS+ was {ep}" + (", in a class of his own." if ep >= 180 else
                                                                  ", among the league's best." if ep >= 140 else "."))
                                     if not pit else
                                     pick(seed + "e", f"He {runs_vs_league(ep)}, {era_word(ep)} by any measure.",
                                          f"That's {an(ep)} {ep} ERA+.",
                                          f"Against the league, it works out to {an(ep)} {ep} ERA+.",
                                          f"He {runs_vs_league(ep)}" + (", in a class of his own." if ep >= 200 else
                                                                         ", among the league's best." if ep >= 130
                                                                         else "."),
                                          f"Adjusted for the league, that's {an(ep)} {ep} ERA+."))  # (a 526 ERA+, ...)
                               if ep >= 100 else ""))
                if not blocks[-1][1]:
                    blocks.pop()
            # his club
            club = club_season(x, t, c)
            share = []
            team_st = [(q, s2) for q, s2 in x.stats["pit" if pit else "bat"].items() if s2.team == st.team]
            if pit:
                tw = (x.regular or {}).get(x.org(t), (0, 0))[0] if x.post else x.rec.get(x.org(t), (0, 0))[0]
                if tw and st.get("w", 0):
                    share.append(f"His {st['w']} wins were {round(100 * st['w'] / tw)}% of the club's.")
                elif st.get("sv", 0) >= 5:
                    share.append(f"He saved {st['sv']} of their wins.")
            else:
                top = [lab for key, lab in (("hr", "home runs"), ("rbi", "RBI"), ("r", "runs"))
                       if max((s2.get(key, 0) for _, s2 in team_st), default=0) == st.get(key, 0) and st.get(key, 0)]
                if top:
                    share.append(f"He led the {x.club(t)} in {listed(top)}.")
            if club or share:
                blocks.append(("h", f"The {x.club(t)}"))
                blocks.append(("p", " ".join([club] + share).strip()))
            # his career
            car = []
            note = x.career_note(k, seed)
            if prize == "Rookie":
                farm = [r for r in x.save["history"].get(k, []) if r["year"] == x.year - 1 and r["stats"]
                        and r["team"] >= len(x.db.franchises)]
                if farm:
                    b2, p2 = collections.Counter(), collections.Counter()
                    for r in farm:
                        (b2 if r["batter"] else p2).update(r["stats"])
                    fl = x.fmt(k, b2 if not pit else None, p2 if pit else None)
                    where = x.db.team_at(max(farm, key=lambda r: sum(r["stats"].values()))["team"])
                    if fl:
                        car.append(f"A year ago he was in the minors" + (f" at {x.db.farm(where)}" if where else "") +
                                   f", where he {verb_line(x, k, fl + ' in ' + str(x.year - 1))}.")
                car.append(f"It was his first full season in the big leagues" + (f", at {age}." if age else "."))
            else:
                svc = x.service(k)
                if note:  # (the season's over: the past tense)
                    note = past_note(note)
                    car.append(note)
                if svc >= 2:
                    car.append(f"It was his {inning(svc)} big-league season" + (f"; he's {age}." if age else "."))
            car.append(x.control_text(k))
            blocks.append(("h", "His career"))
            blocks.append(("p", " ".join(c_ for c_ in car if c_)))
            # the race
            behind = rows[1:3]
            if behind:
                blocks.append(("h", "The race"))
                blocks.append(("p", pick(seed + "r", "He finished ahead of ", "The runners-up: ",
                                         "Also in the running: ", "He beat out ",
                                         "Behind him: ", "He topped ") +
                               listed([f"{x.name(q)}" + (", also of the" if i and qt == behind[0][1] else " of the") +
                                       f" {x.club(qt)}" + (f" ({x.short_line(q)})" if i == 0 and x.short_line(q) else "")
                                       for i, (q, qt, qw) in enumerate(behind)]) + "."))
            short_t = {"MVP": "MVP", "Cy Young": "Cy Young", "Rookie": "Rookie of the Year"}[prize]
            head = pick(seed + "h", f"{name} is the {lga} {short_t}" if prize != "Cy Young" else
                        f"{name} wins the {lga} Cy Young",
                        f"{last} wins {lga} {short_t}",
                        f"{name}'s {short_t} season" if prize != "Rookie" else f"{last} takes {lga} Rookie of the Year",
                        f"{last} is the {lga} {short_t}" if prize != "Cy Young" else f"{last} takes the {lga} Cy Young",
                        f"{lga} {short_t}: {name}", f"{name} is your {lga} {short_t}" if prize != "Cy Young" else
                        f"{name}, {lga} Cy Young winner")
            players = [k] + [q for q, _, _ in behind]
            dek = why
            out.append((("Awards", head, dek, pub, [t] + [qt for _, qt, _ in behind], players, blocks),
                        head, f"{name} ({x.club(t)}): {why}.", N.WEIGHTS["award_won"] * (0.55 if prize != "MVP" else 0),
                        prize, lgi))
    return out


def season_end_articles(x, c):
    out = []
    stats = x.stats
    post = c["postseason"]
    race = c.get("race")
    off = c.get("off") or {}
    user = c["user"]
    stretch = bool(race and race.get("stretch"))
    pub = x.today or 0
    # the free agent big board: the stretch run and the postseason
    fas = off.get("free_agents") or []
    # (the clubs' needs for next season: without their own free agents)
    gone = {r["player"] for r in fas}
    winter = N.club_needs(dict(x.save, rosters={i: [k for k in ks if k not in gone]
                                                for i, ks in x.save["rosters"].items()}), x.db, stats)
    if (stretch or post) and len(fas) >= 5:
        board = fas[:25]
        blocks = [("p", "The best players who can become free agents this winter, with contract projections and best "
                        "fits. Some may re-sign first.")]
        items = []
        # a club fits where it's below the league at his spot (a rotation or a bullpen can take two; a position, one)
        taken = collections.Counter()
        signed = collections.Counter()  # (each signing predicted for a club: less money for the next)
        said_why = set()  # (each reason to stay once on the board)
        said_notes = set()  # (and each career note)
        strength, avg = winter["strength"], winter["avg"]

        def gap(f, role):
            if f not in strength or role not in avg or not avg[role]:
                return 0
            return (avg[role] - strength[f][role]) / avg[role]
        for i, r in enumerate(board):
            k, t = r["player"], r["team"]
            years, pay = projected_contract(r["value"], r["age"] or 30, r.get("pay") or 0)
            role = "CL" if x.role(k)[2] else r["role"]
            room = 2 if role in ("SP", "RP") else 1
            group = "pen" if role in ("RP", "CL") else role

            # (a hitter fits at his secondary position's spots too)
            roles_ = [role] + ([N.FIELD[q] for q in N.second_spots(x.db, k) if q in N.FIELD]
                               if role not in ("SP", "RP", "CL") else [])
            gap_any = lambda f: max(gap(f, r_) for r_ in roles_)

            def fit(f):
                g = gap_any(f)
                if role == "SP" and r.get("hand") == "L" and not strength.get(f, {}).get("LSP"):
                    g += 0.1  # (a rotation with no lefty)
                if role in ("RP", "CL") and r.get("hand") == "L" and not strength.get(f, {}).get("LRP"):
                    g += 0.1
                money = (off.get("committed", {}).get(f) or (0, 0))[0]
                return (g + (0.12 if x.contending(f) else 0) - money / 400_000_000 - 0.2 * signed[f]
                        - (0.15 if f == x.org(t) else 0))  # (his own club: the hole he leaves, less likely to pay)
            fits = sorted((f for f in x.rec if gap_any(f) > 0.05
                           and taken[(f, "pen" if role in ("RP", "CL") else role)] < room), key=fit, reverse=True)
            # will his club keep him? (a career there, money to spend, a contender that needs him at the spot)
            home = x.org(t)
            big = len(x.db.franchises)
            years_at = collections.Counter(r["year"] for r in x.save["history"].get(k, [])
                                           if r["team"] < big and x.db.team_at(r["team"]) == home)
            years_all = {r["year"] for r in x.save["history"].get(k, []) if r["team"] < big}
            share = len(years_at) / len(years_all) if years_all else 0
            committed = {f: (off.get("committed", {}).get(f) or (0, 0))[0] for f in x.rec}
            middle = sorted(committed.values())[len(committed) // 2] if committed else 0
            stay, why_stay = 0, []
            if share >= 0.7 and len(years_at) >= 4:
                stay += 2
                why_stay.append(("he's spent his whole career there", "he's never played anywhere else",
                                 "it's the only big-league home he's known", "he's been with them from the start")
                                if share == 1 else
                                ("he's spent most of his career there", "it's been home for most of his career",
                                 "most of his career has been there"))
            if committed.get(home, 0) <= middle:
                stay += 1
                why_stay.append(("they have the money to keep him", "they can afford to keep him",
                                 "the payroll has room for him", "they can fit him in the budget"))
            if gap(home, role) > 0.1 and r["value"] >= 0.6:
                stay += 1
                why_stay.append(("he fits too well to let go", "a contender can't afford to lose him")
                                if x.contending(home) else
                                (f"they'd have no one to replace him {'in' if NEED_WORDS.get(role, role).endswith(('field', 'rotation', 'pen')) else 'at'} "
                                 f"{NEED_WORDS.get(role, role)}",))
            if x.contending(home):
                stay += 1
            if (r["age"] or 0) >= 37:
                stay += 1
                why_stay.append(("at his age a familiar place makes sense",
                                 "a veteran this late in his career tends to stay put",
                                 "players his age rarely start over somewhere new",
                                 "a short deal to stay is the easy fit"))
            keep = stay >= 3 or (stay >= 2 and not [f for f in fits if f != home])
            pred = home if keep else next((f for f in fits if f != home), None)
            if pred:
                taken[(pred, group)] += 1
                signed[pred] += 1
            why = ""
            for opts_ in why_stay:  # (the first reason, said a way it hasn't been yet)
                start = zlib.crc32(f"{k}why".encode()) % len(opts_)
                why = next((opts_[(start + j) % len(opts_)] for j in range(len(opts_))
                            if opts_[(start + j) % len(opts_)] not in said_why), "")
                if why:
                    said_why.add(why)
                    break
            line = x.line(k, suffix=False)
            desc = x.describe(k)
            text = (f"{cap(desc)}, {r['age']}, {x.club(t)}. " if r["age"] else f"{cap(desc)}, {x.club(t)}. ") + \
                   (f"This season: {line}. " if line else "") + \
                   ((lambda n_: n_ + " " if n_ else "")(x.career_note(k, "fa", used=said_notes)) if line else "") + \
                   ((lambda n_: n_.split(". ")[0].rstrip(".") + ". " if n_ else "")(
                       skills_note(x, k, "fa", said_notes))) + \
                   f"Projection: {N._num(years)} year{'s' if years > 1 else ''}, {N.money(pay)} a season. " + \
                   (f"Best fits: {listed([x.club(f) if f != x.org(t) else f'the {x.club(f)} again' for f in fits[:3]])}. "
                    if fits else "") + \
                   (f"Prediction: re-signs with the {x.club(t)}" +
                    (f"; {why}." if why else ".") if pred is None or pred == x.org(t) else
                    f"Prediction: {x.club(pred)}.")
            items.append((f"{i + 1}. {x.name(k)}", text))
            led_ = x.save.get("ledger")  # (the pick, kept to be graded once the winter's done: fa_picks_articles)
            if led_ is not None:
                fp = led_.setdefault("fa_picks", {}).setdefault(str(x.year), {})
                if str(k) not in fp:
                    fp[str(k)] = dict(was=x.org(t), pick=pred if pred is not None else x.org(t), rank=i + 1,
                                      proj=[years, pay])
                    led_["dirty"] = True
        led_ = x.save.get("ledger")  # (off the board since an earlier edition: not graded)
        fp = ((led_ or {}).get("fa_picks") or {}).get(str(x.year)) or {}
        for ks_ in [ks_ for ks_ in fp if int(ks_) not in {r["player"] for r in board}]:
            del fp[ks_]
            led_["dirty"] = True
        blocks.append(("ol", items))
        head = pick(x.year, f"Top {len(board)} free agents of the {x.year}-{str(x.year + 1)[2:]} offseason",
                    f"The free agent big board: the top {len(board)}",
                    f"The top {len(board)} free agents this winter", f"Ranking the top {len(board)} free agents",
                    f"Free agency {x.year}-{str(x.year + 1)[2:]}: the top {len(board)}",
                    f"Who's on the market: the top {len(board)} free agents")
        out.append((("Free agents", head, "With contract projections and best fits.", pub,
                     list({r["team"] for r in board[:4]}), [r["player"] for r in board], blocks), head,
                    f"{x.name(board[0]['player'])} leads the class.", N.WEIGHTS["trade"] * (1.6 if post else 0.9)))
    # report cards: your club, once its season's over (the postseason; or the season's last day)
    done = post or (race and not any(race["left"].values()))
    norms = c.get("norms") or {}
    if done and user in x.rec and stats.get("bat"):
        lg = int(x.db.teams.get(user, {}).get(4, 0))
        norm = norms.get((x.year, lg))
        g_ = stats["games"].get(user, 0) or 1
        cards = []
        for k, s in stats["bat"].items():
            if s.team != user or s.get("ab", 0) < 1.5 * g_ or x.is_pitcher(k):
                continue
            plus = N.ops_plus(s, norm)
            if plus is None:
                continue
            cards.append((s["ab"], k, plus, False))
        for k, s in stats["pit"].items():
            if s.team != user or s.get("outs", 0) < 0.9 * g_:
                continue
            plus = N.era_plus(s, norm)
            if plus is None:
                continue
            cards.append((s["outs"] * 2, k, plus, True))
        cards.sort(reverse=True)
        if cards:
            blocks = [("p", (f"The {x.full(user)} went {x.record(user)}. " if x.record(user) else "") + f"Every regular graded on his season against the "
                            "league: 100 is average (OPS+ for hitters, ERA+ for pitchers).")]
            rc_notes = set()  # (each career note once in the report cards)
            for _, k, plus, pit in cards[:16]:
                g = report_grade(plus)
                status = x.control_text(k)
                ln_ = x.line(k)
                text = ((f"{ln_[:1].upper() + ln_[1:]}, {an(plus)} {plus} {'ERA+' if pit else 'OPS+'}. ") if ln_ else
                        f"{an(plus).capitalize()} {plus} {'ERA+' if pit else 'OPS+'}. ") + \
                       (standout(x, k, pit, plus) + " " if standout(x, k, pit, plus) else "") + \
                       (lambda n_: n_ + " " if n_ else "")(x.career_note(k, "rc", used=rc_notes)) + \
                       best_game(x, c.get("box") or {}, k, pit, f"{k}{x.year}bg") + status
                blocks.append(("h", f"{x.name(k)}, {x.describe(k)}: {g}"))
                blocks.append(("p", text))
            head = f"{x.club(user)} report cards: grading the {x.year} season"
            out.append((("Report cards", head, "Every regular, graded.", pub, [user], [k for _, k, _, _ in cards[:16]],
                         blocks), head, f"How every {x.club(user)} regular graded out.",
                        N.WEIGHTS["trade"] * 1.0))
    # each club's offseason preview: the postseason (and the season's last day)
    if done and off:
        fa_by = collections.defaultdict(list)
        for r in fas:
            fa_by[r["team"]].append(r)
        ret_by = collections.defaultdict(list)
        for r in off.get("retire") or []:
            ret_by[r["team"]].append(r)
        for t in x.rec:
            blocks = []
            alive = t in (c.get("playoff_clubs") or set()) and not any(
                s["winner"] and t in (s["top"], s["other"]) and s["winner"] != t for s in c["series_all"])
            rec = x.record(t)
            over = pick(f"{t}{x.year}ov", f"{cap(x.poss(t))} {x.year} season is over",
                        f"The {x.club(t)} are done for {x.year}", f"The {x.year} season is in the books for the "
                        f"{x.club(t)}", f"For the {x.club(t)}, {x.year} is over",
                        f"Attention turns to {x.year + 1} for the {x.club(t)}",
                        f"The curtain falls on {x.poss(t)} {x.year}")
            prev_ = club_seasons(x).get(x.org(t), {}).get(x.year - 1)  # (last season's, from the archive)
            w_now = int(rec.split("-")[0]) if rec and rec.split("-")[0].isdigit() else None
            then_ = ""
            if prev_ and w_now is not None and season_games(x, x.year) == season_games(x, x.year - 1):
                dw = w_now - prev_["w"]
                then_ = f" The same record as in {x.year - 1}." if dw == 0 else \
                    pick(f"{t}{x.year}pv", (f" That's {N._num(dw)} more wins than in {x.year - 1}." if dw >= 4 else
                                                f" That's {N._num(-dw)} fewer wins than in {x.year - 1}." if dw <= -4
                                                else f" About the same as {x.year - 1} ({prev_['w']}-{prev_['l']})."),
                             (f" A big step up from {prev_['w']}-{prev_['l']} in {x.year - 1}." if dw >= 8 else
                              f" A step back from {prev_['w']}-{prev_['l']} in {x.year - 1}." if dw <= -8 else
                              f" Last season they went {prev_['w']}-{prev_['l']}."),
                             (f" They won {N._num(dw)} more than in {x.year - 1}." if dw >= 4 else
                              f" They won {N._num(-dw)} fewer than in {x.year - 1}." if dw <= -4 else
                              f" They went {prev_['w']}-{prev_['l']} in {x.year - 1}."),
                             (f" In {x.year - 1} they were {prev_['w']}-{prev_['l']}, so it's real progress." if dw >= 8 else
                              f" In {x.year - 1} they were {prev_['w']}-{prev_['l']}, so it's a step back." if dw <= -8 else
                              f" They were {prev_['w']}-{prev_['l']} the year before." if dw >= 4 or dw <= -4 else
                              f" That's close to their {prev_['w']}-{prev_['l']} of {x.year - 1}."),
                             (f" An improvement on {prev_['w']}-{prev_['l']} a year ago." if dw >= 4 else
                              f" A drop from {prev_['w']}-{prev_['l']} a year ago." if dw <= -4 else
                              f" In {x.year - 1} they were {prev_['w']}-{prev_['l']}."),
                             (f" They went {prev_['w']}-{prev_['l']} the year before."))
            blocks.append(("p", (((f"{cap(x.poss(t))} {x.year} season goes on" if alive else over) +
                                  (f", after {an(rec)} {rec} regular season." if rec else ".")) if post else
                                 pick(f"{t}{x.year}fin", f"The {x.full(t)} finished {rec}.",
                                      f"The {x.full(t)} ended the season at {rec}.",
                                      f"The {x.full(t)} wrapped up the season {rec}.",
                                      f"For the {x.full(t)}, the final record: {rec}.",
                                      f"The {x.full(t)} closed the books at {rec}.",
                                      f"Final record for the {x.full(t)}: {rec}.")) + then_))
            leaving = fa_by.get(t, [])
            if leaving:
                blocks.append(("h", "Who could leave"))
                nl = len(leaving[:6])
                blocks.append(("p", pick(f"{t}{x.year}fa", "Free agents after the season, unless the club re-signs them "
                                         "first.",
                                         f"{N._num(nl).capitalize() if nl > 1 else 'One player'} can test the market "
                                         "this winter:" if len(leaving) <= 6 else "Among the players who can test the "
                                         "market this winter:",
                                         "Their contracts are up after the season:",
                                         "Unless they sign again, these players can walk this winter.",
                                         "Headed for free agency, unless they re-sign first:",
                                         "Their deals run out after this season:")))
                said_ = set()
                notes_ = {r["player"]: x.career_note(r["player"], f"{t}{x.year}", short=True, used=said_)
                          for r in leaving[:6]}
                blocks.append(("ul", [f"{x.name(r['player'])}, {x.describe(r['player'])}, {r['age']}"
                                      + (f": {x.line(r['player'])}" if x.line(r["player"]) and not
                                         x.line(r["player"]).startswith(".000 with no homers") else "")
                                      + (f", {notes_[r['player']]}" if notes_[r["player"]] else "")
                                      for r in leaving[:6]]))
            if ret_by.get(t):
                blocks.append(("h", "Retirement watch"))
                blocks.append(("ul", [f"{x.name(r['player'])}, {r['age']}, {r['seasons']} seasons"
                                      for r in ret_by[t][:4]]))
            money, n = (off.get("committed") or {}).get(t, (0, 0))
            if money:
                blocks.append(("h", "Committed payroll"))
                allm = sorted((v_[0] for v_ in (off.get("committed") or {}).values() if v_ and v_[0]), reverse=True)
                rk_ = allm.index(money) + 1 if money in allm else None
                where_ = ("" if not rk_ else " That's the most in the majors." if rk_ == 1 else
                          " Only one club has more committed." if rk_ == 2 else
                          " Nobody has less on the books." if rk_ == len(allm) else
                          f" That ranks {inning(rk_)} in the majors." if rk_ <= 5 or rk_ >= len(allm) - 4 else "")
                np_, be_ = f"{N._num(n)} player{'s' if n != 1 else ''}", "are" if n != 1 else "is"
                blocks.append(("p", pick(t, f"{N.money(money)} is committed to {np_} for {x.year + 1}.",
                                         f"{N.money(money)} for {np_} already under contract for "
                                         f"{x.year + 1}.",
                                         f"They have {np_} signed for {x.year + 1}, at {N.money(money)}.",
                                         (f"{cap(np_)} {be_} already under contract for {x.year + 1}, "
                                          f"totaling {N.money(money)}." if n < len(N.NUMBERS) else
                                          f"They already have {n} players under contract for {x.year + 1}, totaling "
                                          f"{N.money(money)}."),
                                         f"For {x.year + 1}, {np_} {be_} signed, for {N.money(money)}.",
                                         f"The {x.year + 1} payroll already has {N.money(money)} for {np_}.") + where_))
            need = winter["needs"](t)
            if need:
                lg_ = int(x.db.teams.get(x.org(t), {}).get(4, 0))
                blocks.append(("h", "Biggest needs"))
                blocks.append(("ol", need_lines(x, t, need, leaving, ret_by.get(t, []),
                                                (c.get("norms") or {}).get((x.year, lg_)), winter)))
            if len(blocks) <= 1:
                continue
            head = pick(f"{t}{x.year}hd", f"{x.club(t)} offseason preview", f"Offseason preview: {x.club(t)}",
                        f"The {x.club(t)} head into the winter",
                        f"What's next for the {x.club(t)}", f"The {x.club(t)}' winter ahead" if x.club(t).endswith(("s", "Sox")) else f"The winter ahead for the {x.club(t)}",
                        f"{x.club(t)}: the offseason outlook")
            dek = pick(f"{t}{x.year}dk", "Who could leave, the payroll and the needs.",
                       "Free agents, money and the holes to fill.",
                       "What's expiring, what's committed and what's missing.",
                       "The winter ahead: departures, payroll and needs.",
                       "The departures, the payroll and the shopping list.", "Who's leaving, what's owed and what they need.")
            out.append((("Offseason", head, dek, pub, [t],
                         [r["player"] for r in leaving[:6]] + list(winter["roster_of"].get(t, [])) +
                         [k for k, st in stats.get("bat", {}).items() if st.team == t] +
                         [k for k, st in stats.get("pit", {}).items() if st.team == t], blocks), None, None, 0))
    return out


# ---- the offseason in review (spring training and the season's first two weeks) -----------------------------------
DIV_ORDER = (2, 1, 0, 5, 4, 3)  # (AL East, Central, West, then the NL's)
REVIEW_GRADES = ((0.9, "A"), (0.6, "A-"), (0.35, "B+"), (0.15, "B"), (0.03, "B-"), (-0.1, "C+"), (-0.3, "C"),
                 (-0.55, "C-"), (-99, "D"))


def season_start(x):
    """The regular season's first day and whether it's early enough for the spring's stories (spring training, or
    the season's first two weeks), or (None, False) in the postseason"""
    games = x.save["games"]
    if not games or x.post:
        return None, False
    start = min(g["day"] for g in games)
    newest = max((g["day"] for g in games if g["played"]), default=None)
    return start, newest is None or newest - start <= N.SCOUT_DAYS


def winter(x, start):
    """What changed over the winter: dict(year (this season's), prev (last season's), bat, pit (last season's lines,
    {key: Counter} with .team), was {key: last season's club}, now {key: his club now, or None}, records {team: (W,
    L)}, runs {team: (scored, earned runs allowed, outs)}, trades [this winter's])"""
    db = x.db
    big = len(db.franchises)
    year = N.day(start).year
    prev = year - 1
    bat, pit, was = {}, {}, {}
    w, l = collections.Counter(), collections.Counter()
    scored, er, outs = collections.Counter(), collections.Counter(), collections.Counter()
    for k, rows in x.save["history"].items():
        for r in rows:
            if r["year"] != prev or r["team"] >= big or not r["stats"]:
                continue
            t = db.franchises[r["team"]]
            d = bat if r["batter"] else pit
            st = d.setdefault(k, collections.Counter())
            st.update(r["stats"])
            st.team = t
            was[k] = t
            if r["batter"]:
                scored[t] += r["stats"].get("r", 0)
            else:
                w[t] += r["stats"].get("w", 0)
                l[t] += r["stats"].get("l", 0)
                er[t] += r["stats"].get("er", 0)
                outs[t] += r["stats"].get("outs", 0)
    now = {}
    for k, i in (x.save.get("placed") or {}).items():  # (the rosters, the second lists and the disabled lists)
        t = db.team_at(i)
        now[k] = x.org(t) if t else None
    if not now:  # (an older reader: the big-league rosters)
        now = {k: db.franchises[i] for i, ks in x.save["rosters"].items() if i < big for k in ks}
    lo = (datetime.date(prev, 9, 15) - N.DAY0).days + 1
    trades = [tr for tr in x.save["trades"] if lo <= tr["day"] < start]
    now = {k: t if x.org(t) in x.db.franchises else None for k, t in now.items()}  # (EA's bonus teams: unsigned)
    return dict(year=year, prev=prev, bat=bat, pit=pit, was=was, now=now, records={t: (w[t], l[t]) for t in w},
                runs={t: (scored[t], er[t], outs[t]) for t in db.franchises}, trades=trades)


def prev_value(x, wt, k):
    return N.player_value(x.db, k, wt["bat"].get(k), wt["pit"].get(k))


def playing_time(x, wt, k):
    """0..1: how much of a regular's playing time he had last season"""
    b, p = wt["bat"].get(k), wt["pit"].get(k)
    if x.is_pitcher(k):
        if not p:
            return 0.0
        return min(1.0, p.get("outs", 0) / (450 if x.role(k)[0] == "SP" else 180))
    return min(1.0, (b or {}).get("ab", 0) / 450)


def weight(x, wt, k):
    """what a player he is, by last season: his value, more for a regular's playing time (a few games prove little)"""
    return prev_value(x, wt, k) * (0.2 + 0.8 * playing_time(x, wt, k))


def prev_line(x, wt, k):
    """ ".285 with 12 HR and 40 RBI" for last season, or "" """
    b, p = wt["bat"].get(k), wt["pit"].get(k)
    return x.fmt(k, b if b and b.get("ab", 0) >= 15 else None, p if p and p.get("outs", 0) >= 15 else None)


def offseason_review(x, c):
    """Every club's winter graded, the way a site grades the offseason as spring training ends: who each signed
    (with the contract), traded for and lost, what it means against last season and the needs, and a grade. One
    article, by division. [(article, head, body, score)]"""
    start, early = season_start(x)
    if not start or not early:
        return []
    wt = winter(x, start)
    if len(wt["bat"]) < 200:  # (no last season in the history: a new dynasty)
        return []
    db = x.db
    year, prev = wt["year"], wt["prev"]
    pub = start - 1
    clubs = list(db.franchises)
    got_by = collections.defaultdict(dict)  # (club: {player: (from, for [players])}), this winter's trades
    gave_by = collections.defaultdict(dict)
    for tr in wt["trades"]:
        a, b = tr["sides"]
        for me, them in ((a, b), (b, a)):
            t = x.org(me["team"])
            for k in them["players"]:
                got_by[t][k] = (x.org(them["team"]), me["players"])
            for k in me["players"]:
                gave_by[t][k] = x.org(them["team"])
    # last season's needs (the rosters as they ended it) and the needs now, both by last season's numbers
    prev_stats = {"bat": wt["bat"], "pit": wt["pit"]}
    old_rosters = collections.defaultdict(list)
    for k, t in wt["was"].items():
        old_rosters[clubs.index(t)].append(k)
    old = N.club_needs(dict(x.save, rosters=dict(old_rosters)), db, prev_stats)
    new = N.club_needs(x.save, db, prev_stats)
    norms = c.get("norms") or {}
    clubs_info = {}
    for t in clubs:
        arrivals = [k for k, t2 in wt["now"].items() if t2 == t and x.name(k) != "an unnamed player" and wt["was"].get(k) not in (None, t)
                    and (playing_time(x, wt, k) >= 0.12 or prev_value(x, wt, k) >= 0.5)]
        departures = [k for k, t2 in wt["was"].items() if t2 == t and x.name(k) != "an unnamed player" and wt["now"].get(k) != t
                      and (playing_time(x, wt, k) >= 0.25 or prev_value(x, wt, k) >= 0.6)]
        arrivals.sort(key=lambda k: -prev_value(x, wt, k) * (0.5 + 0.5 * playing_time(x, wt, k)))
        departures.sort(key=lambda k: -prev_value(x, wt, k) * (0.5 + 0.5 * playing_time(x, wt, k)))
        roster = new["roster_of"].get(t, [])
        info = new["info"]

        def starts(k):  # (he'll be a regular: the best at his spot, or in the top five starters / four relievers)
            if k not in info:
                return False
            role = info[k][0]
            mates = sorted((q for q in roster if q in info and info[q][0] == role), key=lambda q: -info[q][2])
            return k in mates[:5 if role == "SP" else 4 if role == "RP" else 1]
        gain = sum(weight(x, wt, k) * (1.0 if starts(k) else 0.45) for k in arrivals)
        # (a veteran nobody signed, 37 or older, may be retiring: half a loss)
        loss = sum(weight(x, wt, k) * (0.5 if not wt["now"].get(k) and (x.age(k) or 0) >= 37 else 1.0)
                   for k in departures)
        old_needs = old["needs"](t)
        filled = [r for r in old_needs if any(info.get(k, (None,))[0] == {"LSP": "SP", "LRP": "RP", "CL": "RP"}.get(r, r)
                                              and starts(k) and weight(x, wt, k) >= 0.3
                                              and not (info[k][0] == "SP" and x.staff_role(k, t) == "pen")  # (in relief)
                                              for k in arrivals)]
        still = new["needs"](t)
        # new deals with his own club this winter (last season's contracts against these): a free agent re-signed,
        # or a young player's extension past his free-agent year
        kept = []
        before = x.save.get("contracts_before") or {}
        for k, t2 in wt["now"].items():
            if t2 != t or wt["was"].get(k) != t or k not in before or k not in x.contracts:
                continue
            (p0, y0), (p1, y1) = before[k], x.contracts[k]
            if y1 <= max(y0 - 1, 0) and not (y0 <= 1 and p1 != p0):
                continue  # (the same deal, a year on)
            svc = x.service(k)
            if playing_time(x, wt, k) < 0.2 and prev_value(x, wt, k) < 0.5:
                continue  # (a minor leaguer's or bench player's new deal isn't news)
            if y0 <= 1 and svc >= N.FREE_AGENT_SEASONS and y1 >= 1:
                kept.append((k, p1, y1, "re-signed", 0))
            elif svc < N.FREE_AGENT_SEASONS and y1 >= 3 and y1 > N.FREE_AGENT_SEASONS - svc:
                kept.append((k, p1, y1, "extended", y1 - (N.FREE_AGENT_SEASONS - svc)))
        kept.sort(key=lambda z: -prev_value(x, wt, z[0]))
        stayed = sum(1 for k, t2 in wt["now"].items() if t2 == t and wt["was"].get(k) == t and k in before)
        if stayed and len(kept) > 0.4 * stayed:
            kept = []  # (most of the roster on new deals: the backup isn't last season's, nothing to tell)
        gain += 0.3 * sum(weight(x, wt, z[0]) for z in kept if z[3] == "re-signed")  # (keeping a player he'd lose)
        score = gain - loss + 0.12 * len(filled) - 0.05 * len(still)
        clubs_info[t] = dict(arrivals=arrivals, departures=departures, gain=gain, loss=loss, filled=filled,
                             still=still, old_needs=old_needs, score=score, starts=starts, kept=kept)
    for t, v in clubs_info.items():
        z = v["score"]
        if (not v["arrivals"] and not v["kept"]) or v["gain"] < 0.12:
            z = min(z, -0.15)  # (a quiet winter: a C at best)
        v["grade"] = next(g for lim, g in REVIEW_GRADES if z >= lim)
        v["z"] = z
    c["winter_grades"] = {t: v["grade"] for t, v in clubs_info.items()}  # (for the season preview's blurbs)
    # last season's standing: the record, and where the offense and the pitching ranked
    rs = {t: wt["runs"][t][0] / max(1, sum(wt["records"].get(t, (0, 0)))) for t in clubs}
    era = {t: 27 * wt["runs"][t][1] / wt["runs"][t][2] if wt["runs"][t][2] else 9 for t in clubs}
    rank_r = {t: 1 + sum(1 for o in clubs if rs[o] > rs[t]) for t in clubs}
    rank_e = {t: 1 + sum(1 for o in clubs if era[o] < era[t]) for t in clubs}
    recs = wt["records"]
    games = sorted(sum(v) for v in recs.values())
    full = games and games[0] >= 0.85 * games[-1]  # (every club's games there: a record to give)

    def pos(k):
        return db.pos(k) or x.describe(k)

    def contract(k):
        pay, years = x.pay(k)
        if not pay or not years:
            return ""
        # (the whole deal: one year's pay, or the total and what it pays a season)
        if years == 1:
            return f" (one year, {N.money(pay)})"
        return f" ({N._num(years) if years < 10 else years} years, {N.money(pay * years)} total, {N.money(pay)} a season)"

    blocks = []
    ranked = sorted(clubs, key=lambda t: -clubs_info[t]["score"])
    spent = sum(x.pay(k)[0] * x.pay(k)[1] for t in clubs for k in clubs_info[t]["arrivals"]
                if k not in got_by[t] and x.pay(k)[1])
    signed = sum(1 for t in clubs for k in clubs_info[t]["arrivals"] if k not in got_by[t])
    best, worst = ranked[:3], [t for t in ranked[::-1] if clubs_info[t]["grade"] in ("C-", "D")][:2] or ranked[-2:][::-1]
    the = lambda ts: listed([f"the {x.club(t)}" for t in ts])
    intro = pick(year, f"Spring training is winding down, and the winter's moves are mostly made.",
                 f"Opening Day is here, and with it the end of the offseason.",
                 f"With spring training wrapping up, it's time to look back at the winter.",
                 f"The offseason is over, and Opening Day is close.",
                 f"Camps are breaking, and the winter's business is done.",
                 f"Before the first pitch of {year}, a look back at the winter.")
    if signed:
        intro += pick(f"{year}s", f" Clubs signed {signed} players who were in the big leagues last season, for "
                                  f"{N.money(spent)} in all",
                      f" In all, {signed} big-leaguers changed clubs as free agents, for {N.money(spent)}",
                      f" A total of {signed} players with big-league time last season signed new deals elsewhere, for {N.money(spent)} in all",
                      f" Free agency moved {signed} big-leaguers, for {N.money(spent)} combined",
                      f" The winter's free agents: {signed} big-leaguers, {N.money(spent)} in all",
                      f" In all, {signed} big-league free agents found new homes, for {N.money(spent)}") + \
            (f". There {'was' if len(wt['trades']) == 1 else 'were'} also {N._num(len(wt['trades']))} "
             f"trade{'s' if len(wt['trades']) != 1 else ''}." if wt["trades"] else ".")
    blocks.append(("p", intro))
    blocks.append(("p", f"{cap(the(best))} had the best offseasons; {the(worst)} had the worst."))
    blocks.append(("p", pick(f"{year}h", "Here's every club's winter, graded: who it signed, who it traded for, who it "
                                         "lost and what's still missing.",
                             "Every club graded below, with its signings, trades and losses, and what it still "
                             "needs.",
                             "Below, every club's winter: the additions, the losses, the trades and the grade.",
                             "Club by club: what each did this winter and how it grades out.",
                             "Each club's grade is below, along with what it added, what it lost and what it still needs.",
                             "How each club did, with its signings, trades, losses and remaining needs.")))
    best_move = {}
    used = set()  # (the lines used: each once in the article while there are others)
    for d in DIV_ORDER:
        teams = [t for t in clubs if int(db.teams.get(t, {}).get(5, -1)) == d]
        if not teams:
            continue
        blocks.append(("h", ("American League ", "National League ")[d // 3] + N.DIVISIONS[d].split()[1]))
        for t in sorted(teams, key=lambda t: x.full(t)):
            v = clubs_info[t]
            blocks.append(("h3", f"{x.full(t)}: {v['grade']}"))
            fa = [k for k in v["arrivals"] if k not in got_by[t]]
            lines = []
            if fa:
                lines.append("Signed: " + "; ".join(f"{x.name(k)}, {pos(k)}{contract(k)}" for k in fa[:6]))
            for tr in wt["trades"]:
                a, b = tr["sides"]
                for me, them in ((a, b), (b, a)):
                    if x.org(me["team"]) == t:
                        got = ", ".join(f"{pos(k)} {x.name(k)}" for k in them["players"])
                        gave = ", ".join(f"{pos(k)} {x.name(k)}" for k in me["players"])
                        lines.append(f"Trade: acquired {got} from the {x.club(them['team'])} for {gave}")
            for kind in ("re-signed", "extended"):
                ks = [z for z in v["kept"] if z[3] == kind][:4]
                if ks:
                    lines.append(f"{cap(kind)}: " + "; ".join(
                        f"{x.name(k)}, {pos(k)} ({N._num(y) if y < 10 else y} year{'s' if y != 1 else ''}, "
                        f"{N.money(p_ * y)})" for k, p_, y, _, _ in ks))
            if v["departures"]:
                def where(k):
                    if k in gave_by[t]:
                        return f"traded to the {x.club(gave_by[t][k])}"
                    if wt["now"].get(k):
                        return f"signed with the {x.club(wt['now'][k])}"
                    return "unsigned; may retire" if (x.age(k) or 0) >= 37 else "unsigned"
                lost_ = [k for k in v["departures"] if k not in gave_by[t]][:5]  # (the traded: on the Trade line)
                if lost_:
                    lines.append("Lost: " + "; ".join(f"{x.name(k)}, {pos(k)} ({where(k)})" for k in lost_))
            if lines:
                blocks.append(("ul", lines))
            for p_ in review_paragraphs(x, wt, t, v, got_by[t], gave_by[t], full, rank_r, rank_e, norms, used):
                blocks.append(("p", p_))
            if v["arrivals"]:
                best_move[t] = v["arrivals"][0]
    head = pick(year, f"Grading every club's {prev}-{str(year)[2:]} offseason",
                f"Offseason grades: how all 30 clubs did this winter",
                f"Winter report card: grading all 30 clubs",
                f"Who won the winter? Grades for all 30 clubs",
                f"The {prev}-{str(year)[2:]} offseason, graded",
                f"Report card: every club's winter, graded")
    players = [k for t in clubs for k in clubs_info[t]["arrivals"][:3] + clubs_info[t]["departures"][:2]]
    body = f"{cap(the(best[:2]))} had the best winters; {the(worst[:1])} the worst."
    return [(("Offseason review", head, "Who every club signed, traded for and lost, and a grade.", pub, best + worst,
              players, blocks), head, body, N.WEIGHTS["trade"] * 2.2)]


def trait(x, k):
    """what he's known for, the strongest of his tools, or None: "power", "contact", "speed" (hitters: the save's
    ratings now for power and contact, the database's speed), "heat", "finesse", "workhorse" (pitchers: the
    database's primary pitch speed and stamina). Used as words, never the numbers."""
    if x.is_pitcher(k):
        p = getattr(x.db, "pitchers", {}).get(k) or {}
        num = lambda c: int(p[c]) if str(p.get(c, "")).lstrip("-").isdigit() else None
        velo, stamina = num(7), num(2)
        if velo and velo >= 95:
            return "heat"
        if stamina and stamina >= 90 and x.role(k)[0] == "SP":
            return "workhorse"
        if velo and velo <= 82:
            return "finesse"
        return None
    r = (x.save.get("ratings") or {}).get(k)
    sp = x.db.players.get(k, {}).get(23)
    speed = int(sp) if str(sp or "").isdigit() else 0
    best = []
    if r:
        power, contact = 0.3 * r[1] + 0.7 * r[3], 0.3 * r[0] + 0.7 * r[2]
        best += [(power - 82, "power"), (contact - 84, "contact")]
    best.append(((x.save.get("speeds") or {}).get(k, speed) - 86, "speed"))
    d = defense_note(x, k)
    if d in ("elite", "range", "catcher"):
        best.append((2, "glove"))
    elif d == "arm":
        best.append((1, "arm"))
    top = max(best)
    return top[1] if top[0] >= 0 else None


TRAIT_LINES = {
    "power": ("He brings real power.", "He's a legitimate power bat.", "He can change a game with one swing.",
              "The draw is his power.", "He gives the lineup some thump."),
    "contact": ("He's a pure hitter who rarely strikes out.", "He puts the ball in play as well as anyone.",
                "He's a professional hitter, tough to strike out.", "He sprays line drives to all fields."),
    "speed": ("He's a burner on the bases.", "His speed changes games.", "He's one of the fastest players in the game.",
              "He'll steal bases and run down balls in the gap."),
    "glove": ("He's a standout defender.", "His glove plays every day.", "He makes the hard plays look easy.",
              "He saves runs with his defense."),
    "arm": ("He has one of the strongest arms around.", "His arm is a weapon in the field.",
            "Runners think twice about testing his arm.", "He has a rifle for an arm."),
    "heat": ("He's a hard thrower with a big fastball.", "He brings a power arm.", "He lights up the radar gun.",
             "He can blow it past hitters."),
    "finesse": ("He's a finesse pitcher who lives on location.", "He gets by on command more than velocity.",
                "He changes speeds and hits his spots."),
    "workhorse": ("He's a workhorse who goes deep into games.", "He eats innings.",
                  "He's the kind of arm who takes the ball every fifth day and saves the bullpen."),
}
GROUPS = {"2B": "MI", "SS": "MI", "LF": "OF", "CF": "OF", "RF": "OF"}


def review_paragraphs(x, wt, t, v, got, gave, full, rank_r, rank_e, norms, used=None):
    """A club's winter in two paragraphs: what it did (its best addition and what he's known for, the rest, a player
    lost at the spot a new one fills, the losses), then what it means (last season, the needs filled and still open,
    the verdict). Each line once in the article while there are others (used)."""
    seed = f"{wt['year']}{t}rv"
    used = used if used is not None else set()
    C = cap(x.city(t))
    The = f"The {x.club(t)}"
    the = "the" + The[3:]
    arr, dep = v["arrivals"], v["departures"]
    prev = wt["prev"]
    out, first = [], []

    def say(sd, *opts):
        n = zlib.crc32(f"{seed}{sd}".encode())
        order = [(n + i) % len(opts) for i in range(len(opts))]
        # (the same way of saying it for another club, or about another player, is a repeat: by its place in the list)
        i_ = next((i for i in order if (sd, i) not in used), None)
        if i_ is None:  # (all used: start the list over)
            for i in range(len(opts)):
                used.discard((sd, i))
            i_ = order[0]
        used.add((sd, i_))
        return opts[i_]

    def plus(k):
        pit = x.is_pitcher(k)
        return x.plus((wt["pit"] if pit else wt["bat"]).get(k), pit, prev)

    def did(k):
        """ "hit .285 with 12 HR and 40 RBI (OPS+ 110) for the Mets last season", or "saw little big-league time" """
        frm = wt["was"].get(k)
        line = prev_line(x, wt, k)
        for_ = f" for the {x.club(frm)}" if frm and frm != t else ""
        if not line or playing_time(x, wt, k) < 0.15:
            return f"saw little big-league time{for_} last season"
        pit, pl = x.is_pitcher(k), plus(k)
        return verb_line(x, k, line + " in " + str(prev)).replace(f" in {prev}", "") + \
            (f" ({pl} {'ERA+' if pit else 'OPS+'})" if pl else "") + f"{for_} last season"

    def where(k):
        if k in gave:
            return f"was traded to the {x.club(gave[k])}"
        if wt["now"].get(k):
            return f"signed with the {x.club(wt['now'][k])}"
        return ""

    def pair_text(pr, lead):
        """the new player against the one he replaces: "He takes over at shortstop for Womack ... a clear upgrade" """
        a_, d_ = pr
        pa, pd = plus(a_), plus(d_)
        nm = "He" if lead else x.name(a_)
        r = x.role(a_)[0]
        if r == "SP" and x.staff_role(a_, t) == "pen":
            return ""  # (a starter opening in the bullpen doesn't take anyone's rotation spot yet)
        spot = ("in the rotation" if r == "SP" else "in the bullpen" if r == "RP" else
                f"at {NEED_WORDS.get(r, 'the position')}" if r not in ("LF", "CF", "RF") else "in the outfield")
        gone = where(d_) or "is unsigned"
        if not (pa and pd):
            return f"{nm} takes the place of {x.name(d_)} {spot}."
        d = pa - pd
        verdict = ("a clear upgrade" if d >= 15 else "an upgrade" if d >= 5 else "about even" if d > -5 else
                   "a step down" if d > -15 else "a clear step down")
        stat = "ERA+" if x.is_pitcher(a_) else "OPS+"
        nums = f", with {an(pa)} {pa} {stat} last season to {x.last(d_)}'s {pd}"
        if verdict == "about even":
            return say("pair" + verdict, f"{nm} replaces {x.name(d_)} {spot}, and it's about even{nums}.",
                       f"{nm} steps in for {x.name(d_)} {spot}; call it even{nums}.",
                       f"{nm} for {x.name(d_)} {spot} is a wash{nums}.",
                       f"{nm} takes over for {x.name(d_)} {spot}, and it's close{nums}.",
                       f"{nm} and {x.name(d_)} are about a wash {spot}{nums}.",
                       f"{nm} replaces {x.name(d_)} {spot}; not much changes{nums}.")
        return say("pair" + verdict, f"{nm} takes over {spot} for {x.name(d_)}, who {gone}, and he's {verdict}{nums}.",
                   f"{nm} fills the hole {x.name(d_)} left {spot}, and he's {verdict}{nums}.",
                   f"Swapping {x.name(d_)} for {x.name(a_)} {spot} is {verdict}{nums}." if not lead else
                   f"{nm} replaces {x.name(d_)} {spot}: {verdict}{nums}.",
                   f"{nm} is {verdict} {spot} compared with {x.name(d_)}, who {gone}{nums}.",
                   f"{nm} replaces {x.name(d_)}, who {gone}, {spot}: {verdict}{nums}.")

    def contract_take(k, pay, years, extension=0):
        """his contract against what analysts expected him to get (the free agent board's projection: his value, his
        age), in a sentence: what he signed for and the projection, an overpay (and the need that explains it), a
        little more than expected, fair, good value, a bargain; too long for his age, or low risk. A gap under $1
        million a year is fair."""
        age = x.age(k) or 30
        py, pp = projected_contract(prev_value(x, wt, k), age)
        if extension:
            pp = 0.8 * pp  # (an extension's early years are arbitration years, cheaper)
        if not pay or not pp:
            return ""
        r, over = pay / pp, pay - pp
        yr, mk = N.money(pay), N.money(pp)
        role = x.role(k)[0]
        need = next((r_ for r_ in v["old_needs"] if {"LSP": "SP", "LRP": "RP", "CL": "RP"}.get(r_, r_) == role), None)
        if r >= 1.4 and over >= 1_500_000:
            text = say("over", f"That's an overpay: he signed for {yr} a year, and analysts expected closer to {mk}.",
                       f"They paid a premium: {yr} a year, when the industry figured he'd get about {mk}.",
                       f"{yr} a year is well above the roughly {mk} most projected for him.",
                       f"The price is steep at {yr} a year; projections had him nearer {mk}.",
                       f"They paid up: {yr} a year, against projections around {mk}.",
                       f"At {yr} a year, they paid well over the {mk} or so analysts expected.")
            pit_k = x.is_pitcher(k)
            weak = rank_e[t] if pit_k else rank_r[t]
            if not need and weak >= 20:  # (no single spot, but that side of the game was among the majors' worst)
                text += " " + say("overweak", f"But they were {inning(weak)} in {'ERA' if pit_k else 'runs scored'} last "
                                              f"season and needed {'pitching' if pit_k else 'offense'}, so the price made sense.",
                                  f"Then again, a club that finished {inning(weak)} in "
                                  f"{'ERA' if pit_k else 'runs scored'} had to do something.",
                                  f"{'Pitching' if pit_k else 'Scoring runs'} was their problem last season "
                                  f"({inning(weak)} in the majors), and fixing it costs money.",
                                  f"But {'run prevention' if pit_k else 'offense'} was a problem ({inning(weak)} in the majors last season), and they had to address it.",
                                  f"A club that was {inning(weak)} in {'ERA' if pit_k else 'runs scored'} can't be too picky.",
                                  f"Still, they were {inning(weak)} in {'ERA' if pit_k else 'runs scored'} last season; they needed the help.")
            if need:
                needed = {"SP": "rotation help", "RP": "bullpen help", "LSP": "a lefty starter",
                          "LRP": "a lefty reliever", "CL": "a closer"}.get(need) or \
                    f"{'an' if ROLE_WORDS.get(need, 'x')[0] in 'aeiou' else 'a'} " \
                    f"{ROLE_WORDS.get(need, 'regular')}"
                text += " " + say("overneed", f"But {NEED_WORDS.get(need, need)} was their biggest need, so they were willing to spend.",
                                  f"Then again, they badly needed {needed}.",
                                  f"Getting {needed} was the priority, and that costs money.",
                                  f"Still, {needed} was the top priority, and they got it.",
                                  f"They needed {needed} more than anything, and you pay for what you need.",
                                  f"With {needed} at the top of the list, the price made sense to them.")
        elif r >= 1.15 and over > 1_250_000:
            text = say("rich", f"At {yr} a year, he came in a little above the {mk} or so analysts expected.",
                       f"They paid a bit more than expected: {yr} a year, against projections around {mk}.",
                       f"{yr} a year is slightly above what the industry figured (about {mk}).",
                       f"They paid a little extra: {yr} a year, with projections near {mk}.",
                       f"{yr} a year is a bit rich next to the roughly {mk} projected.",
                       f"The price, {yr} a year, runs a little above the {mk} or so analysts expected.")
        elif r >= 0.85 or abs(over) <= 1_250_000:
            text = say("fair", f"He signed for {yr} a year, right about what analysts expected.",
                       f"{yr} a year is in line with projections.", f"The price, {yr} a year, is fair.",
                       f"At {yr} a year, it's a fair deal.",
                       f"{yr} a year is about what the market said he was worth.",
                       f"No complaints about the price: {yr} a year, right in line with projections.")
        elif r >= 0.6:
            text = say("value", f"At {yr} a year, it's good value; analysts expected him to get about {mk}.",
                       f"{yr} a year is a good price for what he brings.",
                       f"It's a smart deal: {yr} a year, below the {mk} or so projected.",
                       f"{yr} a year comes in under the {mk} or so analysts expected.",
                       f"They got a good price: {yr} a year, with projections near {mk}.",
                       f"At {yr} a year, below the roughly {mk} projected, it's a solid deal.")
        else:
            text = say("bargain", f"At {yr} a year, it's a bargain.", f"{yr} a year is a steal for a player like him.",
                       f"They got him cheap: {yr} a year, well under the {mk} or so analysts expected.",
                       f"{yr} a year, against projections near {mk}, is a steal.",
                       f"A real bargain: {yr} a year, far below the {mk} or so projected.",
                       f"At {yr} a year, they got him for well under what analysts expected (about {mk}).")
        if extension:
            text += " " + say("ext", f"It buys out {N._num(extension)} free-agent year{'s' if extension != 1 else ''}, "
                                     "the real prize in a deal like this.",
                              f"The club gets {N._num(extension)} season{'s' if extension != 1 else ''} it would "
                              "otherwise have had to bid for.",
                              f"It covers {N._num(extension)} year{'s' if extension != 1 else ''} he could have spent "
                              "on the open market.",
                              f"That's {N._num(extension)} year{'s' if extension != 1 else ''} the club won't have to bid for.",
                              f"The real value: {N._num(extension)} free-agent year{'s' if extension != 1 else ''} bought out.",
                              f"He'd have hit the market; now " + ("that year is" if extension == 1 else f"{N._num(extension)} of those years are") + " theirs.")
        elif years - py >= 2 and age >= 31:
            text += " " + say("long", f"And {N._num(years)} years takes him through age {age + years - 1}, longer than "
                                      "most clubs would go.",
                              f"The length is the worry: {N._num(years)} years for a player who's {age}.",
                              f"The back end, through age {age + years - 1}, could be ugly.",
                              f"{N._num(years).capitalize()} years for {an(age)} {age}-year-old is a long commitment.",
                              f"It runs through age {age + years - 1}, and those last years are the risk.",
                              f"By the end, he'll be {age + years - 1}; that's the risk.")
        elif years <= py and r < 1.15:  # (a sensible length: why, by his age, the years and his last season)
            down = "off year" in prev_kind(x, wt, k) or "down" in prev_kind(x, wt, k)
            if pay < 1_000_000:
                text += " " + say("cheap", "At that price, there's no real risk.",
                                  "If it doesn't work, it cost them almost nothing.",
                                  "It's the kind of deal that can only help.",
                                  "The money is small enough that it's all upside.", "It's a low-cost flier.",
                                  "Little money, little risk.")
            elif down:
                text += " " + say("bounce", "If he bounces back, it's a bargain; if not, it's short enough to live with.",
                                  "The length protects them if last season wasn't a fluke.",
                                  f"{'One year' if years == 1 else f'{N._num(years).capitalize()} years'} is a "
                                  "sensible bet on a rebound.",
                                  "It's a bet on a bounce-back, and a short one.",
                                  "If last season was an off year, they'll look smart; if not, it's not long.",
                                  "A short deal is the right way to bet on a rebound.")
            elif years == 1 and age >= 33:
                text += " " + say("old1", f"One year is the right call for {an(age)} {age}-year-old.",
                                  "A one-year deal limits the risk if age catches up with him.",
                                  f"At {age}, one year is all anyone should commit.",
                                  "One year is all the risk they needed to take.",
                                  f"At {age}, a one-year deal makes sense for both sides.",
                                  "A short deal for an older player: smart.")
            elif years == 1:
                text += " " + say("young1", "On a one-year deal, he's playing for his next contract.",
                                  "One year keeps their options open.",
                                  "A one-year deal gives him a chance to earn a bigger one.",
                                  "One year, and he'll be motivated.", "He's betting on himself with a one-year deal.",
                                  "A one-year deal: prove it, then get paid.")
            elif age <= 28 and age + years - 1 < 27:  # (a short deal for a young player: done before his prime)
                text += " " + say("young", f"It covers his age-{age} through age-{age + years - 1} seasons.",
                                  f"He'll be just {age + years - 1} when it ends, with his prime still ahead.",
                                  "It's a short commitment to a young player.",
                                  f"The deal ends at {age + years - 1}; his best years may come after it.",
                                  "They get him young, and they aren't on the hook for long.",
                                  f"At {age}, he'll still be young when it's done.")
            elif age <= 28:
                text += " " + say("prime", f"It covers his age-{age} through age-{age + years - 1} seasons, his prime.",
                                  f"{N._num(years).capitalize()} years for {an(age)} {age}-year-old should get his best seasons.",
                                  "They're buying his prime years, not his decline.",
                                  f"The deal runs through age {age + years - 1}, right through his prime.",
                                  f"At {age}, his best years should be ahead of him, and they're covered.",
                                  "The timing is right: these should be his peak years.")
            else:
                text += " " + say("mid", f"{N._num(years).capitalize()} years is a reasonable bet at {age}.",
                                  f"The length is fair for a player who's {age}.",
                                  f"It ends at age {age + years - 1}, before the decline years.",
                                  f"At {age}, {N._num(years)} years is about right.",
                                  f"The deal ends at {age + years - 1}, which should be fine.",
                                  f"For {an(age)} {age}-year-old, the length is sensible.")
        return text

    def group(k):
        r = x.role(k)[0]
        return GROUPS.get(r, r)
    # a player lost at the spot a new one fills: the two compared
    pair = None
    for a_ in arr[:3]:
        for d_ in dep[:4]:
            if group(a_) and group(a_) == group(d_) and playing_time(x, wt, a_) >= 0.15 and playing_time(x, wt, d_) >= 0.15:
                pair = (a_, d_)
                break
        if pair:
            break
    if arr:
        k = arr[0]
        w = weight(x, wt, k)
        age = x.age(k)
        how = "traded for" if k in got else "signed"
        who = f"{x.describe(k)} {x.name(k)}"
        aged = f"{an(age)} {age}-year-old {x.describe(k)}" if age else f"a {x.describe(k)}"
        if w >= 0.35:
            text = say("lead", f"{The} {how} {who}, who {did(k)}.",
                       f"{C}'s headline addition is {x.name(k)}, {aged} who {did(k)}.",
                       f"The big move: {'trading for' if k in got else 'signing'} {x.name(k)}, {aged} who {did(k)}.",
                       f"{x.name(k)} is the prize of {x.poss(t)} winter: {aged} who {did(k)}.",
                       f"{The} went out and got {x.name(k)}, {aged} who {did(k)}.",
                       f"The winter's biggest move for {the}: {x.name(k)}, {aged} who {did(k)}.")
        elif len(arr) == 1:
            text = say("lead1", f"Their one addition of note is {x.name(k)}, {aged} who {did(k)}.",
                       f"{The} {how} {who}, who {did(k)}, and not much else.",
                       f"The only newcomer of note is {x.name(k)}, {aged} who {did(k)}.",
                       f"{x.name(k)}, {aged} who {did(k)}, is the lone addition of note.",
                       f"The lone addition worth noting: {x.name(k)}, {aged} who {did(k)}.",
                       f"{The} added just one player of note, {x.name(k)}, {aged} who {did(k)}.")
        else:
            text = say("leadn", f"Their top addition is {x.name(k)}, {aged} who {did(k)}.",
                       f"{The} {how} {who}, who {did(k)}.",
                       f"First among the newcomers is {x.name(k)}, {aged} who {did(k)}.",
                       f"{x.name(k)}, {aged} who {did(k)}, leads the new faces.",
                       f"The headliner is {x.name(k)}, {aged} who {did(k)}.",
                       f"The biggest of the new names is {x.name(k)}, {aged} who {did(k)}.")
        tr = trait(x, k)
        if tr:
            text += " " + say("trait" + tr, *TRAIT_LINES[tr])
        if x.role(k)[0] == "SP" and x.staff_role(k, t) == "pen":
            text += " " + say("longman", "For now he's in the bullpen, with a rotation spot possible later.",
                              "He's opening the season in the bullpen, not the rotation.",
                              "They have him working out of the bullpen to start.",
                              "He starts in the bullpen and could move into the rotation.",
                              "The bullpen is his home for now; the rotation could come later.",
                              "He'll begin the year as a reliever.")
        pay, yrs = x.contracts.get(k, (0, 0))
        if k not in got and yrs and x.service(k) >= N.FREE_AGENT_SEASONS:  # (a free agent's deal, judged)
            take = contract_take(k, pay, yrs)
            if take:
                text += " " + take
        kind = prev_kind(x, wt, k)
        if kind:
            text += " " + kind
        first.append(text)
        if pair and pair[0] == k:
            first += [pt_ for pt_ in [pair_text(pair, True)] if pt_]
        rest = [q for q in arr[1:4] if not pair or q != pair[0]]
        if rest:  # (each with a word on him: what he's known for, a bargain deal)
            adj = {"power": "power-hitting", "contact": "contact-hitting", "speed": "speedy", "heat": "hard-throwing",
                   "glove": "slick-fielding", "arm": "strong-armed",
                   "finesse": "crafty", "workhorse": "durable"}

            def desc(q):  # (what he is, his name, a bargain note)
                d = f"{adj.get(trait(x, q), '')} {x.describe(q)}".strip()
                pay, yrs = x.contracts.get(q, (0, 0))
                _, pp = projected_contract(prev_value(x, wt, q), x.age(q) or 30)
                note = ""
                if q not in got and pay and pp and pay <= 0.75 * pp and pp - pay >= 500_000:
                    note = f", a bargain at {N.money(pay)} a year"
                return d, x.name(q), note
            ds, parts = [], [desc(q) for q in rest]
            for i, (d, nm_, note) in enumerate(parts):  # ("right-handed starters Kip Wells and Jason Rincon")
                same = [p_ for p_ in parts if p_[0] == d]
                if len(same) > 1:
                    if same[0][1] == nm_:
                        pl = d[:-3] + "men" if d.endswith("man") else d + "s"
                        ds.append(f"{pl} " + listed([p_[1] + (f" ({p_[2][2:]})" if p_[2] else "") for p_ in same]))
                    continue
                ds.append(f"{d} {nm_}{note}")
            if any("," in d_ for d_ in ds) and len(ds) > 2:  # (a bargain note inside: semicolons between them)
                lst = "; ".join(ds[:-1]) + "; and " + ds[-1]
            elif any("," in d_ for d_ in ds):  # (two: the note's comma closed before the "and")
                lst = ds[0] + ("," if "," in ds[0] else "") + " and " + ds[1] if len(ds) > 1 else ds[0]
            else:
                lst = listed(ds)
            first.append(say("rest", f"They also added {lst}.", f"Also new: {lst}.",
                             f"They also brought in {lst}.", f"The rest of the haul: {lst}.",
                             f"Other additions: {lst}.", f"They also picked up {lst}."))
        # (several new arms, none of them an ace: the winter was about pitching depth)
        arms = [q for q in arr if x.is_pitcher(q)]
        paired = set(pair[:2]) if pair else set()
        if len(arms) >= 2 and x.is_pitcher(arr[0]):  # (the big move was an arm, and there's more behind him)
            more = [x.last(q) for q in arms if q != arr[0]]
            if len(more) > 4:  # (a long list of names: the first three and a count)
                more = more[:3] + [f"{N._num(len(more) - 3)} others"]
            first.append(say("depthlead", f"Behind {x.last(arr[0])}, the rest was about pitching depth.",
                             f"{listed(more)} {'adds' if len(more) == 1 else 'add'} pitching depth behind {x.last(arr[0])}.",
                             "The staff has more options than it did last season.",
                             f"{x.last(arr[0])} wasn't the only new arm; the staff is deeper all around.",
                             "They also added to their pitching depth.",
                             f"After {x.last(arr[0])}, the moves were mostly about depth on the mound."))
        elif len(arms) >= 2 and not any((plus(q) or 0) >= 135 and playing_time(x, wt, q) >= 0.15 for q in arms):
            sps = sum(x.role(q)[0] == "SP" for q in arms)
            unit = "rotation" if sps == len(arms) else "bullpen" if sps == 0 else "staff"
            n_ = N._num(len(arms))
            first.append(say("depth", "The theme was pitching depth.",
                             f"That's {n_} new arms, which matters once injuries start piling up.",
                             "It adds up to more pitching depth, if not a new ace." if unit != "bullpen" else
                             "It adds up to a deeper bullpen, if not a new closer.",
                             f"If nothing else, the {unit} is deeper than it was in October.",
                             f"Pitching depth was the focus: {n_} new arms.",
                             f"None of them is a headliner, but {n_} more arms give the {unit} some cover.",
                             f"The {unit} has more options than it did last season."))
        elif (len(arms) == 1 and arms[0] != arr[0] and arms[0] not in paired
              and (plus(arms[0]) or 0) < 105):  # (one arm, not the main move, not a replacement compared below)
            first.append(say("depth1", f"{x.last(arms[0])} is pitching depth more than a difference-maker.",
                             f"{x.last(arms[0])} gives them another arm.",
                             f"{x.last(arms[0])} adds some depth to the staff.",
                             f"{x.last(arms[0])} is more depth than difference-maker.",
                             f"{x.last(arms[0])} is another option for the staff.",
                             f"{x.last(arms[0])} gives them one more arm to work with."))
    elif v.get("kept"):  # (no one new, but a deal with one of their own: not "kept the checkbook closed")
        first.append(say("quietkept", f"{The} didn't add anyone of note from another club.",
                         f"Nobody of note came in for {the}.", f"No new faces of note for {the}.",
                         f"{The} added no one of note from outside.", f"It was a quiet winter on the market for {the}.",
                         f"{The} stayed out of the market for anyone of note."))
    else:
        first.append(say("quiet", f"It was a quiet winter for {the}: no big-leaguer of note came in from another club.",
                         f"{The} didn't add anyone of note from another club.",
                         f"Nobody of note came in for {the}.", f"{The} sat out the winter market.",
                         f"It's the same roster for {the}, more or less.", f"{The} kept their checkbook closed.",
                         f"{The} let the winter pass without a move of note.",
                         f"Free agency came and went without {the} landing anyone.",
                         f"{The} watched the market from the sidelines.",
                         f"No new faces of note for the {x.club(t)} this winter.",
                         f"{The} are running it back with last year's group.",
                         f"{The} were bystanders this offseason."))
    if not arr:  # (a quiet winter: who they're counting on, and a prospect who could fill a hole)
        back = [k for k, t2 in wt["now"].items() if t2 == t and wt["was"].get(k) == t and playing_time(x, wt, k) >= 0.3]
        if back:  # (by how he played: OPS+ or ERA+, and the time he played)
            k = max(back, key=lambda q: (plus(q) or 90) * (0.5 + playing_time(x, wt, q)) *
                    (0.6 if x.role(q)[0] == "RP" else 1.0))  # (a reliever's few innings count for less)
            first.append(say("leanon", f"They'll lean on {x.name(k)}, who {did(k)}, again.",
                             f"The hope rests on returning players like {x.name(k)}, who {did(k)}.",
                             f"{x.name(k)} is back after he {did(k)}, and they'll need more of the same.",
                             f"Their best hope is more from {x.name(k)}, who {did(k)}.",
                             f"Much depends on {x.name(k)} doing it again; he {did(k)}.",
                             f"It starts with {x.name(k)}, who {did(k)}.",
                             f"Another year like the last from {x.name(k)}, who {did(k)}, would go a long way."))
        placed = x.save.get("placed") or {}
        holes = [r for r in v["still"]][:2]
        for need in holes:
            role = {"LSP": "SP", "LRP": "RP", "CL": "RP"}.get(need, need)
            kids = [k for k, t2 in wt["now"].items() if t2 == t and placed.get(k, 0) >= 32 and x.role(k)[0] == role
                    and (x.age(k) or 30) <= 27]
            if kids:
                k = max(kids, key=x.value)
                if x.value(k) >= 0.35:
                    ln = x.line(k)
                    if ln and x.stats.get("last_season"):  # (the spring: last season's, in the past tense)
                        ln = verb_line(x, k, ln + f" in {prev}").replace(f" in {prev}", "") + " last season"
                    elif ln:
                        ln = verb_line(x, k, ln, present=True)
                    spot = {"SP": "in the rotation", "RP": "in the bullpen", "LSP": "as a lefty starter",
                            "LRP": "as a lefty in the bullpen", "CL": "at closer"}.get(need) or \
                        (f"in {NEED_WORDS.get(need, need)}" if need in ("LF", "CF", "RF") else
                         f"at {NEED_WORDS.get(need, need)}")
                    first.append(say("kid", f"The answer {spot} could come from within: {x.name(k)}, {x.age(k)}"
                                            + (f", who {ln}" if ln else "") + ".",
                                     f"Keep an eye on {x.name(k)}, {an(x.age(k))} {x.age(k)}-year-old who could get a "
                                     f"shot {spot}" + (f"; he {ln}" if ln else "") + ".",
                                     f"{x.name(k)}, {x.age(k)}, is the in-house option {spot}"
                                     + (f"; he {ln}" if ln else "") + ".",
                                     f"They may look inside {spot}: {x.name(k)}, {x.age(k)}"
                                     + (f", who {ln}" if ln else "") + ".",
                                     f"{x.name(k)}, {x.age(k)}, could get his chance {spot}"
                                     + (f"; he {ln}" if ln else "") + ".",
                                     f"An internal option {spot} is {x.name(k)}, {x.age(k)}"
                                     + (f", who {ln}" if ln else "") + "."))
                    break
    if pair and not (arr and pair[0] == arr[0]):
        first += [pt_ for pt_ in [pair_text(pair, False)] if pt_]
    if v.get("kept"):
        k, pay, yrs, kind, ext = v["kept"][0]
        thru = wt["year"] + yrs - 1
        if kind == "re-signed":
            lead_ = say("kept", f"They kept {x.name(k)}, re-signing him for {N._num(yrs)} year{'s' if yrs != 1 else ''}.",
                        f"{x.name(k)}, who could have left as a free agent, is back on {an(N._num(yrs))} {N._num(yrs)}-year deal.",
                        f"They brought back {x.name(k)} through {thru}.",
                        f"They re-signed {x.name(k)}, keeping him through {thru}.",
                        f"{x.name(k)} stays, on {an(N._num(yrs))} {N._num(yrs)}-year deal.",
                        f"Rather than let him walk, they brought {x.name(k)} back through {thru}.")
        else:
            lead_ = say("extend", f"They locked up {x.name(k)} through {thru}.",
                        f"{x.name(k)} signed {an(N._num(yrs))} {N._num(yrs)}-year extension.",
                        f"They extended {x.name(k)} through {thru}.",
                        f"{x.name(k)} is signed through {thru} now.",
                        f"They added {N._num(yrs)} year{'s' if yrs != 1 else ''} to {x.name(k)}'s deal.",
                        f"{x.name(k)} isn't going anywhere: he's signed through {thru}.")
        take = contract_take(k, pay, yrs, ext)
        first.append(lead_ + (" " + take if take else ""))
    if dep and not (pair and pair[1] == dep[0]):
        k = dep[0]
        wh = where(k)
        # (how he left: "left to sign with the Orioles" / "was traded to the Royals"; "signed with ..." after who)
        went = (f"was traded to the {x.club(gave[k])}" if k in gave else
                f"left to sign with the {x.club(wt['now'][k])}" if wt["now"].get(k) else "")
        tn = x.tenure(k, x.year)
        if went and k not in gave and tn and tn[1] >= 5 and tn[2]:  # (his whole career there)
            went += say("lv", f", ending a run of {N._num(tn[1])} seasons, his whole career",
                      f" after {N._num(tn[1])} seasons, all of them here", f" after his whole career, {N._num(tn[1])} seasons, with them")
        went2 = wh
        if weight(x, wt, k) >= 0.3 and wh:
            first.append(say("loss", f"Losing {x.name(k)}, who {did(k)}, hurts; he {went}.",
                             f"The big loss is {x.name(k)}, who {went2}. He {did(k)}.",
                             f"{x.name(k)} {went} after he {did(k)}.",
                             f"They'll miss {x.name(k)}, who {did(k)}; he {went}.",
                             f"{x.name(k)}, who {did(k)}, {went}.",
                             f"Their biggest loss: {x.name(k)}, who {did(k)} and {went}."))
        elif weight(x, wt, k) >= 0.3:
            first.append(say("unsigned", f"{x.name(k)}, who {did(k)}, hasn't signed anywhere" +
                             (" and may retire." if (x.age(k) or 0) >= 37 else "."),
                             f"{x.name(k)} is still a free agent" + (f" at {x.age(k)}." if x.age(k) else "."),
                             f"{x.name(k)}, who {did(k)}, is still unsigned" +
                             (" and could retire." if (x.age(k) or 0) >= 37 else "."),
                             f"{x.name(k)} hasn't found a new home yet" + (" and may be done." if (x.age(k) or 0) >= 37 else "."),
                             f"No deal yet for {x.name(k)}, who {did(k)}" + (" and may retire." if (x.age(k) or 0) >= 37 else "."),
                             f"{x.name(k)} remains on the market" + (f" at {x.age(k)}." if x.age(k) else ".")))
        elif len(dep) >= 2:
            first.append(say("lost", f"They lost {listed([x.name(q) for q in dep[:3]])}.",
                             f"Gone: {listed([x.name(q) for q in dep[:3]])}.",
                             f"{cap(listed([x.name(q) for q in dep[:3]]))} are gone.",
                             f"They said goodbye to {listed([x.name(q) for q in dep[:3]])}.",
                             f"Departures: {listed([x.name(q) for q in dep[:3]])}.",
                             f"Not back: {listed([x.name(q) for q in dep[:3]])}."))
        else:
            first.append(f"{x.name(k)} {went}." if went else f"{x.name(k)} is still unsigned.")
    out.append(" ".join(first))
    # what it means
    second = []
    w, l = wt["records"].get(t, (0, 0))
    rr, re_ = rank_r[t], rank_e[t]
    past = f"{an(w)} {w}-{l} season" if full and w + l else ""
    weak = [z for z in (f"{inning(rr)} in runs scored" if rr >= 22 else "", f"{inning(re_)} in ERA" if re_ >= 22 else "")
            if z]
    strong = [z for z in (f"{inning(rr)} in runs scored" if rr <= 5 else "", f"{inning(re_)} in ERA" if re_ <= 5 else "")
              if z]
    if weak:
        second.append(say("weak", f"Coming off {past}, when they were {listed(weak)} in the majors, they needed a lot."
                          if past else f"They were {listed(weak)} in the majors last season; they needed a lot.",
                          f"After {past or 'last season'} ({listed(weak)}), there was plenty to fix.",
                          f"This was a club that finished {listed(weak)} in the majors.",
                          f"Last season they were {listed(weak)}; the to-do list was long.",
                          f"They had work to do after finishing {listed(weak)}.",
                          f"Finishing {listed(weak)} in the majors left a lot to fix.",
                          f"The numbers from last season ({listed(weak)}) told them where to start."))
    elif strong and (not past or w > l):
        second.append(say("strong", f"After {past or 'last season'} ({listed(strong)} in the majors), the job was "
                                    "keeping it together.",
                          f"They were {listed(strong)} in the majors last season; the core was already there.",
                          f"This is a club that finished {listed(strong)} in the majors, so the goal was to hold steady.",
                          f"They were {listed(strong)} last season, so there wasn't much to fix.",
                          f"Finishing {listed(strong)} in the majors left little to change."))
    elif past:
        second.append(say("past", f"They went {w}-{l} last season.", f"Last season ended at {w}-{l}.",
                          f"They finished {w}-{l} a year ago.", f"Last year's record: {w}-{l}.",
                          f"They were {w}-{l} last season.", f"A year ago, they went {w}-{l}."))
    # (the rotation and a lefty for it, or the bullpen and a lefty or a closer for it: the specific one says both)
    nw_ = lambda rs: [r for r in rs if not (r == "SP" and "LSP" in rs) and not (r == "RP" and ({"LRP", "CL"} & set(rs)))]
    nw = lambda rs: listed([NEED_WORDS.get(r, r) for r in nw_(rs)])
    if v["filled"]:
        second.append(say("filled", f"They filled {nw(v['filled'])}, the "
                                    f"{'biggest hole' if len(nw_(v['filled'])) == 1 else 'biggest holes'} on last "
                                    "season's roster.",
                          f"The additions go right where they were weakest: {nw(v['filled'])}.",
                          f"They addressed their biggest need, {nw(v['filled'])}.",
                          f"{cap(nw(v['filled']))} {'was' if len(nw_(v['filled'])) == 1 else 'were'} the priority, and they "
                          "took care of it.",
                          f"They went after {nw(v['filled'])}, and got it done."))
    still = [r for r in v["still"] if r not in v["filled"]]
    still = [r for r in still if not (r == "LRP" and "RP" in still) and not (r == "LSP" and "SP" in still)][:2]
    fieldish = all(r in ROLE_WORDS or r == "C" for r in still)
    fields = [NEED_WORDS.get(r, r).endswith("field") for r in still]  # ("in left field", "at first base")
    at_ = "in" if fields and all(fields) else "at" if not any(fields) else ""
    one = len(nw_(still)) == 1  # (two needs said as one, "closer": one)
    if still:
        second.append(say("still", f"Still missing: {nw(still)}.",
                          f"{cap(nw(still))} could still use {'an upgrade' if one else 'upgrades'}." if fieldish else
                          f"{cap(nw(still))} {'is' if one else 'are'} still a question.",
                          f"The roster still has {'a hole' if one else 'holes'}: {nw(still)}.",
                          f"{cap(nw(still))} {'is still a weak spot' if one else 'are still weak spots'}.",
                          f"There's still work to do {at_} {nw(still)}." if fieldish and at_ else
                          f"They still need help with {nw(still)}.",
                          f"They still don't have an answer {at_} {nw(still)}." if fieldish and at_ else
                          f"{cap(nw(still))} {'remains' if one else 'remain'} unsettled."))
    g = v["grade"]
    worse = g[0] in "CD" and v["loss"] > v["gain"] + 0.1
    if not still and arr and worse:  # (no hole, but thinner: one line, not two that argue)
        second.append(say("noholeworse", "There's no glaring hole, but the roster got thinner, not better.",
                          "Every spot is covered, though with less talent than last year.",
                          "Nothing's missing on paper, but they lost more than they added.",
                          "Every position has a name on it, but the talent isn't what it was.",
                          "They're covered everywhere, just with less than before.",
                          "The holes are filled, but the roster is thinner than it was."))
    elif not still and arr:
        second.append(say("nohole", "There's no obvious hole left on the roster.",
                          "On paper, they've covered every spot.", "It's hard to find a weak spot on this roster now.",
                          "Every spot is accounted for.", "There's nothing glaring left to fix.",
                          "The roster looks complete."))
    if arr and g[0] in "AB" and weight(x, wt, arr[0]) >= 0.3:
        k = arr[0]
        second.append(say("best", f"The best move: {'getting' if k in got else 'signing'} {x.name(k)}.",
                          f"{x.name(k)} is the move that makes the winter.",
                          f"Landing {x.name(k)} is what lifts the grade.",
                          f"The {x.last(k)} {'trade' if k in got else 'signing'} is the one to remember.",
                          f"The headliner: {x.name(k)}.",
                          f"Bringing in {x.name(k)} was the big one.",
                          f"{x.name(k)} is the prize of their winter."))
    elif g[0] in "CD" and (dep or still) and not (not still and arr and worse):
        if worse:
            second.append(say("worse", "It's a step back on paper.", "They're worse than they were in October.",
                              "They lost more than they added.", "The roster got thinner, not better.",
                              "It's hard to see how they're better.",
                              *(["That's a lot of talent out the door for little in return."]
                                if v["loss"] - v["gain"] >= 0.5 else []),
                              "More went out the door than came in.",
                              "On paper, this roster is a notch below last year's."))
        else:
            second.append(say("enough", "They needed to do more.", "It doesn't add up to enough.",
                              "They haven't done enough.", "Nothing here moves the needle.",
                              *([("A quiet winter won't fill " if not arr else "What they added doesn't fill ")
                                 + ("that hole." if len(still) == 1 else "those holes.")] if still else []),
                              "The holes are still there.", "They'll go into the season hoping it's enough.",
                              "They'll need their young players to step up.",
                              "For a club with this many holes, it was a quiet offseason.",
                              "They'll be counting on better luck, not better players.",
                              "It's hard to see where the improvement comes from.",
                              "The winter didn't change much.",
                              "There's still a lot riding on players who struggled last year.",
                              "A few more moves would have helped."))
    if second:
        out.append(" ".join(second))
    return out


def prev_kind(x, wt, k):
    """A sentence on last season against his career before it ("He's coming off a career year."), or "" """
    pit = x.is_pitcher(k)
    big = len(x.db.franchises)
    rate = (lambda st: 27 * st["er"] / st["outs"] if st.get("outs") else None) if pit else \
        (lambda st: (st["h"] + 1.5 * st["hr"]) / st["ab"] if st.get("ab") else None)
    last = (wt["pit"] if pit else wt["bat"]).get(k)
    if not last or (last.get("outs", 0) < 120 if pit else last.get("ab", 0) < 200):
        return ""
    tot = collections.Counter()
    for r in x.save["history"].get(k, []):
        if r["year"] < wt["prev"] and r["team"] < big and r["batter"] != pit and r["stats"]:
            tot.update(r["stats"])
    if (tot.get("outs", 0) < 300) if pit else (tot.get("ab", 0) < 600):
        return ""
    now, before = rate(last), rate(tot)
    gap = (before - now) if pit else (now - before)
    big_gap = 0.80 if pit else 0.040
    s = f"{k}pk"
    if gap >= big_gap:
        return pick(s, "He's coming off a career year.", "It was the best season he's had in a while.",
                    "Last season was a career year; the question is whether he can repeat it.",
                    "He's coming off his best year.", "He's coming off the best season of his career.",
                    "Last season was his best; repeating it is the question.", "He's never been better than last season.")
    if -gap >= big_gap:
        return pick(s, "It was an off year by his standards, so there's a bounce-back bet in it.",
                    "His numbers were down last season; they're betting on his track record.",
                    "He's coming off a down year; they're counting on the old him.",
                    "Last season was below his norm; they're counting on a rebound.",
                    "It was a down year, and they're betting it was a blip.",
                    "They're betting on his track record more than last season.")
    return ""


# ---- the scouts' reports (the season's first two weeks) ----------------------------------------------------------
def rating_change(before, now):
    """(contact, power): the change in each, weighted toward right-handed pitching (most of a hitter's at-bats), and
    the side it's mostly on ("L", "R" or None)"""
    cl, pl, cr, pr = (n - b for n, b in zip(now, before))
    dc, dp = 0.3 * cl + 0.7 * cr, 0.3 * pl + 0.7 * pr
    side = None
    for d_l, d_r in ((cl, cr), (pl, pr)):
        if abs(d_l) >= 6 and abs(d_r) <= 2:
            side = "L"
        elif abs(d_r) >= 6 and abs(d_l) <= 2:
            side = "R"
    return dc, dp, side


# what the scouts saw, the ratings' changes in words (never the numbers): {case: lines}
SCOUT_LINES = {
    "both up": (
        "Scouts came away raving: he's driving the ball harder and swinging through fewer pitches.",
        "Scouts noticed how much harder he's hitting the ball, and how often he's squaring it up.",
        "He looks like a better hitter all around, with more pop off the bat and a shorter path to the ball.",
        "Evaluators saw a complete hitter this spring, squaring up more pitches and driving them with authority.",
        "Everything looks sharper at the plate: quicker hands, harder contact, fewer empty swings.",
        "Those who watched him in camp saw a hitter who made real strides, both in power and in contact.",
        "He added strength and cleaned up his swing, and it showed every day in camp.",
        "The bat looks quicker and the approach more mature; scouts liked all of it.",
        "Rival scouts noticed the difference right away: more thump, and fewer swings and misses."),
    "both down": (
        "Scouts saw a slower bat: less pop, and more swings and misses.",
        "The bat looks a step slow, and he isn't driving the ball or making contact the way he did.",
        "Opposing scouts came away worried; he's late on fastballs and the ball isn't jumping.",
        "Nothing looks quite right at the plate: weaker contact and more empty swings.",
        "The decline was easy to spot: softer contact, and holes in the swing that weren't there before.",
        "He's getting beat by velocity he used to handle, and the hard contact has dried up.",
        "In camp he looked like a hitter in decline, both in power and in bat-to-ball skill.",
        "The swing has gotten longer and the bat slower, and scouts noticed both.",
        "He isn't hitting the ball as hard, scouts say, and he's swinging through more pitches."),
    "power up big": (
        "Scouts came away talking about his power; the ball is jumping off his bat.",
        "He's driving the ball with more authority than a year ago.",
        "There's more loft and carry in his swing, and scouts expect more home runs.",
        "He looks stronger, and balls that died on the track last year are leaving the yard.",
        "Evaluators saw a power bat taking shape.",
        "His bat speed has ticked up, and the ball is coming off it harder.",
        "The ball sounds different coming off his bat this spring."),
    "power up": (
        "He's showing a little more pop.", "Scouts noted a bit more power.",
        "The ball's coming off his bat a little harder.", "There's a touch more carry on his fly balls.",
        "He's turning on pitches with a little more authority."),
    "power down big": (
        "His power isn't what it was; balls that used to carry are dying on the warning track.",
        "Scouts saw less bat speed and less pop off the bat.",
        "He isn't driving the ball the way he did.",
        "He's hitting the ball softer than he did a year ago.",
        "The thump is missing; evaluators saw a lot of lazy fly balls.",
        "His bat looks slower, and the hard-hit balls have dried up.",
        "Scouts noticed he isn't hitting the ball as hard."),
    "power down": (
        "He's showing a little less pop.", "Scouts noted a bit less power.",
        "The ball isn't coming off his bat quite as hard.", "His fly balls aren't carrying like they did."),
    "contact up big": (
        "He's squaring up more pitches with a shorter, quicker swing.",
        "His bat-to-ball skills look sharper; he isn't swinging through as many pitches.",
        "He's making more contact, and better contact.",
        "His approach looks more mature: he's laying off bad pitches and barreling good ones.",
        "He's covering the plate better and spraying the ball to all fields.",
        "Pitchers are having a harder time getting it past him.",
        "He's cut down on the empty swings, a big change from a year ago."),
    "contact up": (
        "His contact looks a touch better.", "He's putting the ball in play a bit more.",
        "His swing looks a little shorter.", "He's fouling off tough pitches he used to miss."),
    "contact down big": (
        "He's swinging and missing more than he used to.",
        "His timing looks off; he isn't barreling the ball as often.",
        "Scouts saw a longer swing and more empty ones.",
        "Pitchers are getting the ball past him more often.",
        "He's a step behind on fastballs he used to handle.",
        "Evaluators noticed more chases out of the zone, and more misses in it."),
    "contact down": (
        "His contact has slipped a little.", "He's missing a few more pitches than a year ago.",
        "His timing looks a step off.", "He's rolling over on more pitches than he used to."),
    "but": ("The trade-off: ", "But ", "On the other hand, ", "At the same time, ", "The catch: "),
    "L": ("Most of the change shows against left-handers.", "It's clearest against left-handed pitching.",
          "Lefties are where it shows most.", "The difference is mostly against left-handers."),
    "R": ("Most of the change shows against right-handers.", "It's clearest against right-handed pitching.",
          "Right-handers are where it shows most.", "The difference is mostly against right-handers."),
    "young up": ("At {age}, it's the kind of step forward scouts hope for.", "He's {age}; this could be the start of "
                 "something.", "It's the growth you'd expect from {an} {age}-year-old.", "At {age}, he's still getting "
                 "better.", "He's {age} and figuring it out.", "For {an} {age}-year-old, the arrow is pointing up.",
                 "The best may be yet to come; he's only {age}.", "Young players are supposed to do this, and at {age}, "
                 "he is.", "He's {age}, and the development is showing.", "There's more in there, at {age}.",
                 "A big year could follow for the {age}-year-old.", "His club has to like what it's seeing from {an} "
                 "{age}-year-old."),
    "old up": ("Not bad for {an} {age}-year-old.", "At {age}, he's turning back the clock.",
               "He's {age} and still finding ways to get better.", "Age hasn't caught him yet at {age}.",
               "A rare step forward for a player his age.", "Veterans his age don't usually get better; he did.",
               "At {age}, he's defying the calendar.", "He's {age} going on 28."),
    "old down": ("At {age}, it may be age catching up with him.", "He's {age}, and it's starting to show.",
                 "Time may be catching up with him at {age}.", "That's often how it goes at {age}.",
                 "At {age}, the question is how much is left.", "It's what clubs worry about with {an} {age}-year-old.",
                 "The decline phase may have arrived at {age}.", "Players his age rarely get those skills back.",
                 "His club will have to plan around {an} {age}-year-old in decline.", "The end may be nearer than it "
                 "looked a year ago.", "Father Time is undefeated, and he's {age}.", "Expect a smaller role for a "
                 "player his age."),
    # (a hitter coming off a big year who looks a little worse: not a decline, a step back to expect)
    "both down soft": (
        "Scouts saw a bat that's a hair slower than a year ago, and a few more empty swings.",
        "The contact isn't quite as loud as it was, and he's missing a few more pitches.",
        "A couple of scouts thought the bat looked a tick slower this spring.",
        "He hasn't looked quite as sharp at the plate, with a little less thump and a few more whiffs.",
        "Evaluators noticed some softer contact and a few more swings and misses; nothing alarming yet."),
    "old down good": ("Expect him to take a step back, but at {age} he's still a productive bat.",
                      "Some regression after a big year is normal at {age}.",
                      "A small step back at {age} would still leave him a good hitter.",
                      "He's {age}, so a dip is no surprise, but he's coming off a big year.",
                      "Don't expect a repeat at {age}, but don't count him out either."),
    "young down": ("It's a surprising step back for {an} {age}-year-old.", "At {age}, he should be in his prime; it "
                   "bears watching.", "For {an} {age}-year-old, it's a worrying sign.", "He's only {age}, which makes it "
                   "hard to explain.", "At {age}, he shouldn't be going backward.", "It may be a blip; he's only "
                   "{age}.", "Nobody expected a step back from a player his age."),
}


def scout_text(x, k, before, now, seed, used=None, good=False):
    """What the scouts saw in a hitter: his bat (contact) and his power, better or worse, against which pitchers,
    and what his age says about it, in words (SCOUT_LINES; each line once an article while there are others). A hitter
    who was `good` last season and looks worse gets the gentler lines: a step back to expect, not a decline"""
    dc, dp, side = rating_change(before, now)
    age = x.age(k)
    bits = []
    used = used if used is not None else set()

    def say(case, sd, optional=False):
        """a line not used yet in the article, and not opening with the same two words as one that was; an
        optional one (the age) is left out when they're all used, never repeated"""
        opts = SCOUT_LINES[case]
        n = zlib.crc32(str(sd).encode())
        order = [opts[(n + i) % len(opts)] for i in range(len(opts))]
        start = lambda o: ("start", " ".join(o.split()[:2]).lower())
        out = next((o for o in order if o not in used and start(o) not in used), None) or \
            next((o for o in order if o not in used), None)
        if out is None:
            if optional:
                return ""
            out = order[0]
        used.add(out)
        used.add(start(out))
        return out.format(age=age, an=an(age) if age else "a")
    p_case = ("power up big" if dp >= 6 else "power up" if dp >= 3 else "power down big" if dp <= -6 else
              "power down" if dp <= -3 else None)
    c_case = ("contact up big" if dc >= 6 else "contact up" if dc >= 3 else "contact down big" if dc <= -6 else
              "contact down" if dc <= -3 else None)
    soft = good and dc + dp < 0
    if soft:  # (a big year behind him: no "decline", no "smaller role")
        p_case = {"power down big": "power down"}.get(p_case, p_case)
        c_case = {"contact down big": "contact down"}.get(c_case, c_case)
    fresh = lambda case: any(o not in used for o in SCOUT_LINES[case])
    if dp >= 4 and dc >= 4 and fresh("both up"):
        bits.append(say("both up", seed + "b"))
    elif dp <= -4 and dc <= -4 and fresh("both down soft" if soft else "both down"):
        bits.append(say("both down soft" if soft else "both down", seed + "b"))
    else:  # (one at a time; and once the lines for both are used up, rather than repeat one)
        cases = [z for z in (p_case, c_case) if z]
        if abs(dc) > abs(dp):
            cases.reverse()
        for z in cases:
            bits.append(say(z, seed + z))
        if len(bits) == 2 and ("up" in cases[0]) != ("up" in cases[1]):  # (one better, one worse: a trade-off)
            bits[1] = say("but", seed + "t") + bits[1][0].lower() + bits[1][1:]
    if side:
        bits.append(say(side, seed + "s", optional=True))
    up = dc + dp > 0
    if age:
        case = ("young up" if up and age <= 25 else "old up" if up and age >= 33 else "old down" if not up and age >= 33
                else "young down" if not up and age <= 27 else None)
        if soft and case == "old down":
            case += " good"
        if case:
            bits.append(say(case, seed + "a", optional=True))
    return " ".join(b for b in bits if b)


PITCH_SCOUT_LINES = {
    "velo up": ("There's more on the fastball this spring.", "His fastball has some extra life.",
                "The radar guns liked what they saw: he's throwing harder.", "He's found a little more velocity.",
                "Scouts clocked a livelier fastball than a year ago."),
    "velo down": ("The fastball has lost a little zip.", "He isn't throwing as hard as he did a year ago.",
                  "Scouts noticed a dip in velocity.", "There's less on the fastball this spring.",
                  "The heater doesn't have the same jump."),
    "control up": ("His command is sharper.", "He's hitting his spots more often.", "The control has improved.",
                   "He's around the zone more than he was.", "Scouts saw better command of all his pitches."),
    "control down": ("His command has wavered.", "He's missing his spots more than last year.",
                     "The control isn't what it was.", "He's fallen behind in counts more often.",
                     "Command has been a problem in camp."),
    "stuff up": ("His secondary pitches are sharper.", "The breaking stuff has more bite.",
                 "His off-speed pitches look better than ever.", "He's added some depth to his other pitches."),
    "stuff down": ("The secondary pitches aren't as crisp.", "His off-speed stuff has flattened out.",
                   "The breaking ball doesn't have the same bite.", "His other pitches have lost some of their edge."),
    "stamina up": ("He looks built to go deeper into games.", "He's in better shape to carry a starter's workload."),
    "stamina down": ("He may not go as deep into games as he used to.", "His endurance looks like a question."),
    "young up": ("At {age}, he may just be getting started.", "Not bad for {an} {age}-year-old still learning his craft.",
                 "He's {age}; this could be the start of something."),
    "old up": ("At {age}, he's found something.", "Not bad for {an} {age}-year-old.",
               "He's {age} and still getting better."),
    "old down": ("At {age}, the years may be catching up with him.", "He's {age}, and it may be showing.",
                 "Age could be a factor at {age}."),
    "young down": ("At {age}, it's more likely a blip than a trend.", "He's only {age}; he has time to get it back."),
}


def pitch_change(before, now):
    """(velocity, control, other pitches, stamina): the changes in a pitcher's ratings, the fastball's velocity, his
    control across the pitches he throws both years, his pitch_score less the fastball's part, and his stamina"""
    dv = now["fb"][1] - before["fb"][1]
    ctl_b = [before["fb"][0]] + [q[0] for q in before["pitches"]]
    ctl_n = [now["fb"][0]] + [q[0] for q in now["pitches"]]
    n = min(len(ctl_b), len(ctl_n))
    dc = sum(ctl_n[:n]) / n - sum(ctl_b[:n]) / n
    ob = sorted((sum(q) / 2 for q in before["pitches"]), reverse=True)[:2]
    on_ = sorted((sum(q) / 2 for q in now["pitches"]), reverse=True)[:2]
    ds = (sum(on_) / len(on_) - sum(ob) / len(ob)) if ob and on_ else 0
    return dv, dc, ds, now["stamina"] - before["stamina"]


def pitch_scout_text(x, k, before, now, seed, used):
    """What the scouts saw in a pitcher, in words (no ratings): his fastball, his control, his other pitches, a
    starter's stamina, and his age; each line once an article while there are others"""
    dv, dc, ds, dst = pitch_change(before, now)
    age = x.age(k)

    def say(case, sd, optional=False):
        opts = PITCH_SCOUT_LINES[case]
        n = zlib.crc32(str(sd).encode())
        order = [opts[(n + i) % len(opts)] for i in range(len(opts))]
        out = next((o for o in order if o not in used), None)
        if out is None:
            if optional:
                return ""
            out = order[0]
        used.add(out)
        return out.format(age=age, an=an(age) if age else "a")
    parts = sorted(((abs(dv) / 2.5, "velo up" if dv > 0 else "velo down") if abs(dv) >= 3 else (0, None),
                    (abs(dc) / 2.5, "control up" if dc > 0 else "control down") if abs(dc) >= 3 else (0, None),
                    (abs(ds) / 3, "stuff up" if ds > 0 else "stuff down") if abs(ds) >= 4 else (0, None)),
                   reverse=True)
    bits = [say(case, seed + case) for w_, case in parts if case][:2]
    if x.role(k)[0] == "SP" and abs(dst) >= 8:
        bits.append(say("stamina up" if dst > 0 else "stamina down", seed + "st", optional=True))
    up = sum(w_ * (1 if "up" in case else -1) for w_, case in parts if case) > 0
    if age:
        case = ("young up" if up and age <= 25 else "old up" if up and age >= 33 else "old down" if not up and age >= 33
                else "young down" if not up and age <= 26 else None)
        if case:
            bits.append(say(case, seed + "a", optional=True))
    return " ".join(b for b in bits if b)


def pitch_scouting(x, c, start, on, orgs, wt, used):
    """the pitchers whose ratings changed over the winter: [(key, weight (+ better, - worse), before, now)]"""
    before, now = x.save.get("pitch_ratings_before"), x.save.get("pitch_ratings")
    if not before or not now:
        return []
    out = []
    for k, r in now.items():
        b = before.get(k)
        if not b or b == r or not x.is_pitcher(k):
            continue
        prospect = str(x.db.players.get(k, {}).get(43, "")) == "1"
        if k not in on and not (prospect and k in orgs):
            continue
        dv, dc, ds, dst = pitch_change(b, r)
        w_ = dv / 2.5 + dc / 2.5 + ds / 3
        if max(abs(dv), abs(dc)) < 3 and abs(ds) < 4:
            continue
        out.append((k, w_, b, r))
    return out


def scouting_articles(x, c):
    """The scouts' reports from the season's first two weeks: the hitters whose ratings changed over the winter (the
    game's progression and regression, the save's own before and after: a backup from before the season), across the
    league and on your club. [(article, head, body, score)]"""
    start, early = season_start(x)
    before, now = x.save.get("ratings_before"), x.save.get("ratings")
    if not start or not early or not before or not now:
        return []
    db = x.db
    big = len(db.franchises)
    on = {k: db.franchises[i] for i, ks in x.save["rosters"].items() if i < big for k in ks}
    orgs = {k: x.org(db.team_at(i)) for k, i in (x.save.get("placed") or {}).items() if db.team_at(i)}
    year = N.day(start).year
    pub = max(start, min(x.today or start, start + 3))
    changed = []
    for k, r in now.items():
        b = before.get(k)
        if not b or b == r or x.is_pitcher(k):
            continue
        prospect = str(db.players.get(k, {}).get(43, "")) == "1"
        if k not in on and not (prospect and k in orgs):
            continue
        dc, dp, side = rating_change(b, r)
        if max(abs(dc), abs(dp)) < 3:
            continue
        changed.append((k, dc, dp, b, r))
    wt = winter(x, start)
    if len(changed) < 3 and len(pitch_scouting(x, c, start, on, orgs, wt, None)) < 3:
        return []

    def item(k, b, r, seed, used):
        t = on.get(k) or orgs.get(k)
        title = f"{x.name(k)}, {x.club(t)}" + ("" if k in on else " (prospect)")
        line = prev_line(x, wt, k)
        shown = bool(line) and playing_time(x, wt, k) >= 0.15
        pl = x.plus(wt["bat"].get(k), False, wt["prev"]) if shown else None
        text = scout_text(x, k, b, r, seed, used, good=bool(pl and pl >= 120))
        if shown:
            text += f" Last season: {line}" + (f", {an(pl)} {pl} OPS+." if pl else ".")
        text += recent_game(x, c.get("box") or {}, k, any(z[0] == k and z[1] + z[2] > 0 for z in changed), seed)
        return title, text
    arms = pitch_scouting(x, c, start, on, orgs, wt, None)

    def p_item(k, b, r, seed, used):
        t = on.get(k) or orgs.get(k)
        title = f"{x.name(k)}, {x.club(t)}" + ("" if k in on else " (prospect)")
        line = prev_line(x, wt, k)
        shown = bool(line) and playing_time(x, wt, k) >= 0.15
        pl = x.plus(wt["pit"].get(k), True, wt["prev"]) if shown else None
        text = pitch_scout_text(x, k, b, r, seed, used)
        if shown:
            text += f" Last season: {line}" + (f", {an(pl)} {pl} ERA+." if pl else ".")
        return title, text
    weight_ = lambda z: (z[1] + z[2]) * (0.6 + x.value(z[0]))
    risers = sorted((z for z in changed if z[1] + z[2] > 0), key=weight_, reverse=True)[:8]
    fallers = sorted((z for z in changed if z[1] + z[2] < 0), key=weight_)[:8]
    out = []
    used = set()  # (the lines used: shared by the league's story and your club's, so they don't repeat each other)
    if risers or fallers:
        blocks = [("p", pick(year, "Scouts' reports from the first days of the season: the hitters who look better than a "
                                   "year ago, and the ones who look worse.",
                             "Every spring, some hitters show up stronger and some have lost a step. Here's what the "
                             "scouts saw.",
                             "Some hitters came back better this year, and some didn't. The scouts' notes on both.",
                             "The scouts have seen enough to notice changes. These hitters look better, or worse, than a year ago.",
                             "A new season, a new look for some hitters. Here's who the scouts say has changed.",
                             "Who got better over the winter, and who slipped: the scouts' early reports on the hitters."))]
        if risers:
            blocks.append(("h", "Trending up"))
            blocks.append(("ol", [item(k, b, r, f"{year}{k}", used) for k, dc, dp, b, r in risers]))
        if fallers:
            blocks.append(("h", "Trending down"))
            blocks.append(("ol", [item(k, b, r, f"{year}{k}", used) for k, dc, dp, b, r in fallers]))
        top = (risers or fallers)[0][0]
        head = pick(year, "What the scouts saw: who looks different this season",
                    "Scouting report: the hitters who changed over the winter",
                    "The scouts' early notes: hitters on the rise and on the slide",
                    "New season, new looks: what the scouts say about the hitters",
                    "Who changed over the winter: the scouts on the hitters",
                    "Up and down: the scouts' early reads on the hitters")
        body = f"{x.name(top)} leads the hitters who look better than a year ago." if risers else \
            f"{x.name(top)} leads the hitters who look worse than a year ago."
        players = [z[0] for z in risers + fallers]
        out.append((("Scouting", head, "Who's hitting with more power or better contact, and who's slipped.", pub,
                     list(dict.fromkeys(on.get(k) or orgs.get(k) for k in players)), players, blocks),
                    head, body, N.WEIGHTS["trade"] * 1.2))
    a_up = sorted((z for z in arms if z[1] > 0), key=lambda z: -z[1] * (0.6 + x.value(z[0])))[:8]
    a_dn = sorted((z for z in arms if z[1] < 0), key=lambda z: z[1] * (0.6 + x.value(z[0])))[:8]
    if len(a_up) + len(a_dn) >= 3:
        blocks = [("p", pick(f"{year}pa", "The scouts' notes on the pitchers: who's throwing better than a year ago, "
                                          "and who isn't.",
                             "Some arms come to camp with something new; others have lost a little. Here's what "
                             "the scouts saw on the mound.",
                             "From the radar guns and the bullpen sessions: the pitchers who changed over the winter.",
                             "Who added a pitch, who lost some zip: the scouts on the pitchers.",
                             "The scouts' early reads on the pitchers who changed, for better or worse.",
                             "Not every arm is the same as last year. Here's who the scouts say has changed."))]
        if a_up:
            blocks.append(("h", "Throwing better"))
            blocks.append(("ol", [p_item(k, b, r, f"{year}{k}p", used) for k, w_, b, r in a_up]))
        if a_dn:
            blocks.append(("h", "Not as sharp"))
            blocks.append(("ol", [p_item(k, b, r, f"{year}{k}p", used) for k, w_, b, r in a_dn]))
        top = (a_up or a_dn)[0][0]
        head = pick(f"{year}ph", "What the scouts saw on the mound", "Scouting report: the arms that changed",
                    "Scouts' notes: the pitchers who look different",
                    "The scouts on the pitchers: better and worse", "Who changed on the mound this winter",
                    "Up and down on the mound: the scouts' notes")
        body = (f"{x.name(top)} leads the pitchers who look better than a year ago." if a_up else
                f"{x.name(top)} leads the pitchers who look worse than a year ago.")
        players = [z[0] for z in a_up + a_dn]
        out.append((("Scouting", head, "Who's throwing harder or with better command, and who's slipped.", pub,
                     list(dict.fromkeys(on.get(k) or orgs.get(k) for k in players)), players, blocks),
                    head, body, N.WEIGHTS["trade"] * 1.1))
    user = c.get("user")
    if user in x.rec:
        mine = sorted((z for z in changed if (on.get(z[0]) or orgs.get(z[0])) == user), key=lambda z: -(z[1] + z[2]))
        my_arms = sorted((z for z in arms if (on.get(z[0]) or orgs.get(z[0])) == user), key=lambda z: -z[1])
        if mine or my_arms:
            who_ = "hitters" if not my_arms else "pitchers" if not mine else "players"
            blocks = [("p", f"What the scouts see in the {x.club(user)}' {who_} this season, against a year ago." if
                       x.club(user).endswith(("s", "Sox")) else f"What the scouts see in {x.city(user)}'s {who_} this season.")]
            ups = [z for z in mine if z[1] + z[2] > 0]
            downs = [z for z in mine if z[1] + z[2] < 0]
            if ups:
                blocks.append(("h", "Better"))
                blocks.append(("ol", [item(k, b, r, f"{year}{k}u", used) for k, dc, dp, b, r in ups]))
            if downs:
                blocks.append(("h", "Worse"))
                blocks.append(("ol", [item(k, b, r, f"{year}{k}u", used) for k, dc, dp, b, r in downs[::-1]]))
            steady = [k for k in x.save["rosters"].get(list(db.franchises).index(user), []) if not x.is_pitcher(k)
                      and k in now and k in before and k not in {z[0] for z in mine}]
            if steady and mine:
                blocks.append(("p", "About the same as last year: " + listed([x.name(k) for k in steady]) + "."))
            if my_arms:
                ups_a = [z for z in my_arms if z[1] > 0]
                downs_a = [z for z in my_arms if z[1] < 0]
                if ups_a:
                    blocks.append(("h", "Better on the mound"))
                    blocks.append(("ol", [p_item(k, b, r, f"{year}{k}pu", used) for k, w_, b, r in ups_a]))
                if downs_a:
                    blocks.append(("h", "Worse on the mound"))
                    blocks.append(("ol", [p_item(k, b, r, f"{year}{k}pu", used) for k, w_, b, r in downs_a[::-1]]))
            head = f"{x.club(user)} scouting report: who looks different"
            out.append((("Scouting", head, "Your hitters and pitchers against a year ago." if my_arms else
                         "Your hitters against a year ago.", pub, [user],
                         [z[0] for z in mine] + steady + [z[0] for z in my_arms], blocks), head,
                        f"What the scouts see in the {x.club(user)}' " + ("players." if my_arms else "hitters."),
                        N.WEIGHTS["trade"] * 1.0))
    return out


# ---- who's excelling and who's struggling (the regular season, after its first two weeks) -----------------------
def career_totals(x, k, pit):
    """his big-league totals before this season: Counter (hitters ab, h, hr ...; pitchers outs, er, so, bb ...)"""
    big = len(x.db.franchises)
    tot = collections.Counter()
    for r in x.save["history"].get(k, []):
        if r["year"] < x.year and r["team"] < big and r["batter"] != pit and r["stats"]:
            tot.update(r["stats"])
    return tot


def season_length(x, t):
    """a club's games this season: played and left"""
    t = x.org(t)
    return x.stats.get("games", {}).get(t, 0) + x.left.get(t, 0)


def best_game(x, boxes, k, pit, seed):
    """His best game of the season from the box scores (a big one only: three hits or a homer and three RBI; seven
    innings and a run or none), told with a space after it: "His best night: July 3 against the Tigers, 4-for-5 with
    two home runs. " (or "")"""
    year = x.year
    best = None
    for key_, bx in boxes.items():
        d = key_[0]
        if N.day(d).year != year:
            continue
        for t, rows in bx["pit" if pit else "bat"].items():
            r = next((r for r in rows if r[0] == k), None)
            if r is None:
                continue
            score = pit_score(r) if pit else bat_score(r)
            big = (r[1] >= 21 and (r[3] if r[3] is not None else r[4]) <= 1) if pit else (r[3] >= 3 or r[5] and r[4] >= 3)
            if big and (best is None or score > best[0]):
                best = (score, d, key_[1] if key_[2] == t else key_[2], r)
    if not best:
        return ""
    _, d, opp, r = best
    dt = N.day(d)
    words = pit_words(x, r, seed, opp) if pit else bat_words(x, r, seed)
    nm = x.name(k)
    words = words[len(nm) + 1:] if words.startswith(nm + " ") else None
    if not words:
        return ""
    when = f"{N.AP_MONTHS[dt.month - 1]} {dt.day}"
    vs = "" if x.club(opp) in words else f" against the {x.club(opp)}"
    return pick(seed, f"His best game: {when}{vs}, when he {words}. ",
                f"The high point came {when}{vs}: he {words}. ",
                f"Best of all, on {when}{vs}, he {words}. ",
                f"His top game came {when}{vs}, when he {words}. ",
                f"The standout: {when}{vs}, when he {words}. ",
                f"On {when}{vs}, he {words}, his best day of the year. ")


def recent_game(x, boxes, k, up, seed):
    """A game from the last week that fits the story, said after his season line: his best (excelling), or his
    worst, or a sign of life (struggling): "Most recently, he went 3-for-4 with two home runs against the Tigers on
    Tuesday." "" without one"""
    if not boxes or not x.today:
        return ""
    pit = x.is_pitcher(k)
    games = []
    for key_, bx in boxes.items():
        d, h, a = key_[:3]
        if not x.today - 7 <= d <= x.today:
            continue
        for t, rows in bx["pit" if pit else "bat"].items():
            r = next((r for r in rows if r[0] == k), None)
            if r is not None:
                games.append((d, h if t == a else a, r))
    if not games:
        return ""
    if pit:
        good = lambda r: r[1] >= 18 and (r[3] if r[3] is not None else r[4]) <= 2 or (r[1] <= 6 and not r[4] and len(r) > 7 and r[7] == "S")
        bad = lambda r: (r[3] if r[3] is not None else r[4]) >= 5
        score = lambda r: pit_score(r)
    else:
        good = lambda r: r[3] >= 3 or r[5] or r[4] >= 3
        bad = lambda r: r[1] >= 4 and not r[3]
        score = bat_score
    pk = lambda tag, *o: o[zlib.crc32(f"{seed}{tag}".encode()) % len(o)]

    def when(d):
        dt = N.day(d)
        return dt.strftime("%A") if x.today - d <= 5 else f"{N.AP_MONTHS[dt.month - 1]} {dt.day}"

    def said(d, opp, r):
        w = pit_words(x, r, seed, opp) if pit else bat_words(x, r, seed)
        nm = x.name(k)
        w = ("he" + w[len(nm):]) if w.startswith(nm + " ") else w
        if w.startswith(nm + "'"):
            return ""
        if not pit and r[1] >= 4 and not r[3]:  # (an 0-fer: the strikeouts, if many)
            w = f"he went 0-for-{r[1]}" + (f" with {N._num(r[7])} strikeouts" if r[7] >= 2 else "")
        return f"{w} on {when(d)}" if x.club(opp) in w else f"{w} against the {x.club(opp)} on {when(d)}"
    if up:
        best = [z for z in games if good(z[2])]
        if not best:
            return ""
        d, opp, r = max(best, key=lambda z: (score(z[2]), z[0]))
        w = said(d, opp, r)
        return pk("u", f" Last time out: {w}.", f" It hasn't let up: {w}.", f" The latest example: {w}.",
                  f" Just this week, {w[0].lower() + w[1:] if w.startswith('The ') else w}." if x.today - d <= 5 else f" Last time out: {w}.",
                  f" The latest: {w}.", f" And again: {w}.") if w else ""
    rough = [z for z in games if bad(z[2])]
    life = [z for z in games if good(z[2])]
    if life and (not rough or max(z[0] for z in life) > max(z[0] for z in rough)):
        d, opp, r = max(life, key=lambda z: z[0])
        w = said(d, opp, r)
        return pk("l", f" There are signs of life: {w}.", f" Maybe it's turning: {w}.",
                  f" One good sign: {w}.",
                  f" He may be coming around: {w}.", f" A hopeful sign: {w}.", f" There's reason for hope: {w}.") if w else ""
    if rough:
        d, opp, r = max(rough, key=lambda z: z[0])
        w = said(d, opp, r)
        return pk("d", f" It hasn't gotten better: {w}.", f" The latest: {w}.", f" Last time out: {w}.",
                  f" It's still a struggle: {w}.", f" No sign of a turnaround: {w}.", f" It hasn't turned: {w}.") if w else ""
    return ""


def form_item(x, k, kind, used, seed):
    """(title, text): his season so far against his career and last season, what the sample size says, and what his
    ratings (hitters) or his strikeouts and walks (pitchers) say about whether it lasts"""
    pit = x.is_pitcher(k)
    bat, pst = x.lines(k)
    st = pst if pit else bat
    t = st.team
    g = x.stats.get("games", {}).get(t, 0) or 1
    total = season_length(x, t) or 162
    c = x.career(k)
    tot = career_totals(x, k, pit)
    up = kind in ("best", "career year", "breakout")
    bits = []

    def say(sd, *opts):  # (a way of saying it not used yet in this article, by its place in the list, while one's left)
        n = zlib.crc32(str(sd).encode())
        group = ("say", re.sub(r"[A-Z][\w.'-]*|[\d.,/]+", "", str(opts[0]))[:40], len(opts))
        taken = next((u for u in used if isinstance(u, tuple) and u[:3] == group), None)
        taken = set(taken[3]) if taken else set()
        order = [(n + i) % len(opts) for i in range(len(opts))]
        i_ = next((i for i in order if i not in taken and opts[i] not in used), order[0])
        used.discard(next((u for u in used if isinstance(u, tuple) and u[:3] == group), None))
        taken.add(i_)
        used.add(group + (frozenset(taken) if len(taken) < len(opts) else frozenset(),))
        used.add(opts[i_])
        return opts[i_]
    pl = x.plus(st, pit)
    if pit:
        era = 27 * st["er"] / st["outs"]
        rec = f"{st['w']}-{st['l']} with " if st.get("gs") or st["outs"] >= 12 * max(st.get("g", 1), 1) else ""
        sv = f"{st['sv']} saves and " if st.get("sv", 0) >= 5 else ""
        bits.append(f"He's {rec}{sv}{an(f'{era:.2f}')} {era:.2f} ERA" + (f" ({pl} ERA+)" if pl else "") +
                    f" in {ip(st['outs'])} innings, with {st.get('so', 0)} strikeout{'s' if st.get('so', 0) != 1 else ''} and {st.get('bb', 0)} walk{'s' if st.get('bb', 0) != 1 else ''}."
                    .replace("He's 0 saves", "He has 0 saves"))
        if not rec:
            bits[-1] = bits[-1].replace("He's ", "He has ", 1)
    else:
        sl = x.slash(st)
        hl_ = sl or N.rate3(st['h'] / st['ab'])
        hrs_ = f"{st['hr']} home run{'s' if st['hr'] != 1 else ''}"
        bits.append(say(seed + "l", f"He's hitting {hl_} with {hrs_} and {st['rbi']} RBI"
                        + (f", {an(pl)} {pl} OPS+." if pl else "."),
                        (f"{cap(an(pl))} {pl} OPS+ so far: {hl_}, {hrs_}, {st['rbi']} RBI." if pl else
                         f"He's at {hl_} with {hrs_} and {st['rbi']} RBI."),
                        f"The line: {hl_}, {hrs_}, {st['rbi']} RBI" + (f" ({pl} OPS+)." if pl else "."),
                        f"So far: {hl_}, {hrs_}, {st['rbi']} RBI" + (f", {an(pl)} {pl} OPS+." if pl else "."),
                        f"He's batting {hl_}, with {hrs_} and {st['rbi']} RBI" + (f" ({pl} OPS+)." if pl else "."),
                        f"His numbers: {hl_}, {hrs_}, {st['rbi']} RBI" + (f", {an(pl)} {pl} OPS+." if pl else ".")))
    # against his career and last season
    if pit:
        era = 27 * st["er"] / st["outs"]
        if tot.get("outs"):
            cera = 27 * tot["er"] / tot["outs"]
            bits.append(say(seed + "c", f"His career ERA coming in was {cera:.2f}.", f"He came in with a career {cera:.2f} ERA.",
                            f"That's against {an(f'{cera:.2f}')} {cera:.2f} ERA for his career.",
                            f"For his career, he was at {cera:.2f} coming in.", f"His career mark coming in: {cera:.2f}.",
                            f"He entered the season with a career ERA of {cera:.2f}."))
        if c and c.get("last") is not None:
            lp = [r for r in x.save["history"].get(k, []) if r["year"] == x.year - 1 and not r["batter"] and r["stats"]
                  and r["team"] < len(x.db.franchises)]
            p2 = collections.Counter()
            for r in lp:
                p2.update(r["stats"])
            p2.team = x.db.franchises[lp[-1]["team"]] if lp else None
            lpl = x.plus(p2, True, x.year - 1) if lp else None
            bits.append(say(seed + "ls", f"Last season it was {c['last']:.2f}" + (f" ({lpl} ERA+)." if lpl else "."),
                            f"A year ago: {an(f'{c['last']:.2f}')} {c['last']:.2f} ERA" +
                            (f", {an(lpl)} {lpl} ERA+." if lpl else "."),
                            f"In {x.year - 1} his ERA was {c['last']:.2f}" + (f" ({lpl} ERA+)." if lpl else "."),
                            f"Last year he was at {c['last']:.2f}" + (f", {an(lpl)} {lpl} ERA+." if lpl else "."),
                            f"His {x.year - 1} ERA: {c['last']:.2f}" + (f" ({lpl} ERA+)." if lpl else "."),
                            f"He finished last season at {c['last']:.2f}" + (f" ({lpl} ERA+)." if lpl else ".")))
    else:
        if tot.get("ab"):
            avg = tot["h"] / tot["ab"]
            per = round(600 * tot["hr"] / tot["ab"])
            bits.append(say(seed + "c", f"He's a career {N.rate3(avg)} hitter who has averaged {per} home runs per "
                                        "600 at-bats.",
                            f"He came in a career {N.rate3(avg)} hitter, averaging {per} home runs every 600 at-bats.",
                            f"His career numbers: {N.rate3(avg)}, and {per} home runs per 600 at-bats.",
                            f"For his career, he's a {N.rate3(avg)} hitter with {per} home runs per 600 at-bats.",
                            f"The track record: {N.rate3(avg)}, with {per} home runs for every 600 at-bats.",
                            f"Coming in, he'd hit {N.rate3(avg)} for his career, {per} home runs per 600 at-bats."))
        pace = round(st["hr"] * total / g)
        if g < total and st["hr"] >= 3 and pace >= 25 * total / 162:  # (25 home runs over 162 games, scaled to this season)
            bits.append(say(seed + "h", f"He's on pace for {pace} home runs.", f"That's {an(pace)} {pace}-homer pace.",
                            f"At this rate he'd finish with {pace} home runs.", f"Keep it up and it's {pace} homers.",
                            f"The home run pace: {pace}."))
        last = [r for r in x.save["history"].get(k, []) if r["year"] == x.year - 1 and r["batter"] and r["stats"]
                and r["team"] < len(x.db.franchises)]
        if last:
            b2 = collections.Counter()
            for r in last:
                b2.update(r["stats"])
            if b2.get("ab", 0) >= 100:
                b2.team = x.db.franchises[last[-1]["team"]]
                lpl = x.plus(b2, False, x.year - 1)
                l2 = x.slash(b2) or N.rate3(b2['h'] / b2['ab'])
                bits.append(say(seed + "ls", f"Last season he hit {l2} with {b2['hr']} home runs"
                                + (f", {an(lpl)} {lpl} OPS+." if lpl else "."),
                                f"A year ago: {l2}, {b2['hr']} home runs" + (f", {an(lpl)} {lpl} OPS+." if lpl else "."),
                                f"In {x.year - 1} he hit {l2} with {b2['hr']} home runs" +
                                (f" ({lpl} OPS+)." if lpl else "."),
                                (f"Last season: {an(lpl)} {lpl} OPS+ ({l2}, {b2['hr']} home runs)." if lpl else
                                 f"Last season: {l2}, {b2['hr']} home runs."),
                                f"He's coming off {l2} with {b2['hr']} home runs" + (f", {an(lpl)} {lpl} OPS+." if lpl
                                                                                     else ".")))
    # the sample
    n = st["outs"] // 3 if pit else st["ab"]
    unit = "innings" if pit else "at-bats"
    small, mid = (100, 250) if not pit else (40, 100) if x.role(k)[0] == "SP" else (20, 45)
    if n < small:
        bits.append(say(seed + "s", f"It's only {n} {unit}, so it's early.", f"It's a small sample: {n} {unit}.",
                        f"That's still a small sample, {n} {unit}.", f"Only {n} {unit} so far; plenty can change.",
                        f"With just {n} {unit}, it's too soon to say."))
    elif n < mid:
        bits.append(say(seed + "s", f"Over {n} {unit}, it's starting to look like more than a hot streak." if up else
                        f"Over {n} {unit}, it's more than a slow start.",
                        f"After {n} {unit}, it's no longer a small sample.",
                        f"With {n} {unit} in, it's more than a few good games." if up else
                        f"With {n} {unit} in, it's more than a few bad games.",
                        f"That's {n} {unit} now, enough to take seriously.",
                        f"There's enough here, {n} {unit}, to start believing it." if up else
                        f"There's enough here, {n} {unit}, for his club to be concerned.",
                        f"At {n} {unit}, it's a real sample.",
                        f"This isn't a few weeks anymore: {n} {unit}."))
    else:
        bits.append(say(seed + "s", f"With {n} {unit}, it's who he's been this season.",
                        f"Over {n} {unit}, this is no fluke." if up else f"Over {n} {unit}, it's a lost season so far.",
                        f"{n} {unit} in, it's for real." if up else f"{n} {unit} in, it isn't a slump; it's his season.",
                        f"At {n} {unit}, there's no more waiting for it to even out.",
                        f"{n} {unit} is plenty to go on.", f"After {n} {unit}, this is who he is this year."))
    # will it last? hitters by their ratings against last season's; pitchers by strikeouts and walks
    if pit:
        if tot.get("outs", 0) >= 150 and st["outs"] >= 45:
            k9, ck9 = 27 * st.get("so", 0) / st["outs"], 27 * tot.get("so", 0) / tot["outs"]
            b9, cb9 = 27 * st.get("bb", 0) / st["outs"], 27 * tot.get("bb", 0) / tot["outs"]
            if up and (k9 - ck9 >= 1.0 or cb9 - b9 >= 0.8):
                bits.append(say(seed + "r", f"The strikeouts back it up: {k9:.1f} per nine innings, against {ck9:.1f} for "
                                            "his career." if k9 - ck9 >= 1.0 else
                                f"He's walking fewer hitters: {b9:.1f} per nine, against {cb9:.1f} for his career.",
                                f"It isn't just luck: he's striking out {k9:.1f} per nine (career {ck9:.1f})."
                                if k9 - ck9 >= 1.0 else f"His control is better: {b9:.1f} walks per nine (career {cb9:.1f}).",
                                f"The strikeouts are up, {k9:.1f} per nine against a career {ck9:.1f}." if k9 - ck9 >= 1.0 else
                                f"The walks are down, {b9:.1f} per nine against a career {cb9:.1f}.",
                                f"There's substance to it: {k9:.1f} strikeouts per nine, up from his career {ck9:.1f}." if k9 - ck9 >= 1.0 else
                                f"There's substance to it: {b9:.1f} walks per nine, down from his career {cb9:.1f}.",
                                f"He's missing more bats than ever ({k9:.1f} per nine, career {ck9:.1f})." if k9 - ck9 >= 1.0 else
                                f"He's throwing more strikes ({b9:.1f} walks per nine, career {cb9:.1f})."))
            elif up:
                bits.append(say(seed + "r", "His strikeouts and walks are about what they've always been, so some of "
                                            "this is luck.",
                                "Nothing in his strikeouts or walks has changed much; expect some regression.",
                                "The strikeouts and walks haven't changed, so some regression is likely.",
                                "Under the hood, his strikeouts and walks look the same; luck may be helping.",
                                "His strikeout and walk rates haven't moved, which points to some luck.",
                                "The peripherals haven't changed much; don't be surprised if he comes back to earth."))
            elif ck9 - k9 >= 1.0 or b9 - cb9 >= 0.8:
                bits.append(say(seed + "r", f"The strikeouts are down: {k9:.1f} per nine, against {ck9:.1f} for his career."
                                if ck9 - k9 >= 1.0 else
                                f"The walks are up: {b9:.1f} per nine, against {cb9:.1f} for his career.",
                                f"He isn't missing bats like he did ({k9:.1f} strikeouts per nine, career {ck9:.1f})."
                                if ck9 - k9 >= 1.0 else f"His control has slipped: {b9:.1f} walks per nine (career {cb9:.1f}).",
                                f"He's striking out fewer: {k9:.1f} per nine, down from his career {ck9:.1f}." if ck9 - k9 >= 1.0 else
                                f"He's walking more: {b9:.1f} per nine, up from his career {cb9:.1f}.",
                                f"The swing-and-miss is down ({k9:.1f} per nine, career {ck9:.1f})." if ck9 - k9 >= 1.0 else
                                f"The control is off ({b9:.1f} walks per nine, career {cb9:.1f}).",
                                f"There's a reason: his strikeouts are down to {k9:.1f} per nine (career {ck9:.1f})." if ck9 - k9 >= 1.0 else
                                f"There's a reason: his walks are up to {b9:.1f} per nine (career {cb9:.1f})."))
            else:
                bits.append(say(seed + "r", "His strikeouts and walks are in line with his career, so he should bounce "
                                            "back.",
                                "The strikeouts and walks look like the old him; the results should follow.",
                                "His strikeouts and walks haven't changed, so the ERA should come down.",
                                "Under the hood, he's the same pitcher; expect a rebound.",
                                "His strikeout and walk rates are normal, which suggests bad luck.",
                                "The peripherals look fine, so better days should be ahead."))
    else:
        before, now = (x.save.get("ratings_before") or {}).get(k), (x.save.get("ratings") or {}).get(k)
        if before and now:
            dc, dp, side = rating_change(before, now)
            best = max((dp, "power", 1), (dc, "contact", 0), key=lambda z: abs(z[0]))
            # (the ratings never in the text: what a scout would have seen in them)
            saw_up = {"power": ("more pop in his swing", "the ball carrying farther off his bat",
                                "line drives with more authority behind them", "harder contact than a year ago"),
                      "contact": ("a shorter, quicker swing", "more balls hit on the barrel",
                                  "a better eye and a more compact swing")}
            saw_down = {"power": ("less pop in his bat", "the ball dying at the warning track",
                                  "slower bat speed", "softer contact than a year ago"),
                        "contact": ("a longer swing with more holes in it", "more swings and misses at hittable pitches",
                                    "timing that was a step off")}
            what = lambda d: pick(seed + "w", *(saw_up if d > 0 else saw_down)[best[1]])
            if up and best[0] >= 3:
                bits.append(say(seed + "r", f"The scouts saw it coming: they noticed {what(1)} in spring training.",
                                f"It's no surprise to the scouts, who saw {what(1)} this spring.",
                                f"Analysts point to {what(1)}; this looks real.",
                                f"The scouts noticed {what(1)} back in the spring, so this may last.",
                                f"It backs up what the scouts saw in camp: {what(1)}.",
                                f"This was coming; the scouts saw {what(1)} in spring training."))
            elif up and best[0] <= -3:
                bits.append(say(seed + "r", f"Scouts are skeptical; they saw {what(-1)} this spring, so it may not last.",
                                f"The scouts aren't sold: they noticed {what(-1)} in spring training.",
                                f"The scouts have doubts; this spring they saw {what(-1)}.",
                                f"It may not last: scouts noticed {what(-1)} in camp.",
                                f"Scouts saw {what(-1)} this spring, which makes it hard to trust.",
                                f"Not everyone is buying it; the scouts saw {what(-1)} this spring."))
            elif up:
                bits.append(say(seed + "r", "Scouts haven't seen anything different in his swing, so expect him to cool "
                                            "off some.",
                                "Scouts say he looks like the same hitter as last year; some of this is a hot streak.",
                                "The scouts say nothing has changed, so he's likely to come back to earth.",
                                "He's the same hitter to the scouts' eyes; expect him to cool off.",
                                "Scouts don't see a new hitter, just a hot one.",
                                "Nothing in the scouting reports has changed; some of this should fade."))
            elif best[0] <= -3:
                bits.append(say(seed + "r", f"Scouts saw it this spring: {what(-1)}. It may be more than a slump.",
                                f"It isn't only bad luck; scouts noticed {what(-1)} in spring training.",
                                f"Analysts point to {what(-1)}, which showed up as early as spring training.",
                                f"It could last: scouts saw {what(-1)} this spring.",
                                f"The scouts flagged it in camp: {what(-1)}.",
                                f"There's a reason for it; scouts saw {what(-1)} back in the spring."))
            elif best[0] >= 3:
                bits.append(say(seed + "r", f"Scouts liked what they saw this spring, {what(1)}; the numbers should come.",
                                f"The scouts say he's better than this: they saw {what(1)} in camp.",
                                f"The scouts saw {what(1)} this spring; he should turn it around.",
                                f"The scouts liked him in camp ({what(1)}), so this should pass.",
                                f"Better days should be coming; scouts saw {what(1)} in spring training.",
                                f"The scouts saw {what(1)} this spring, so they expect him to come around."))
            else:
                bits.append(say(seed + "r", "Scouts say his swing looks the same as last year, so he should come around.",
                                "Nothing looks different to the scouts; it looks like a slump.",
                                "The scouts see the same hitter as last season; this should pass.",
                                "To the scouts, he looks the same; give it time.",
                                "Nothing's changed in his swing, the scouts say, so expect a turnaround.",
                                "He looks like himself to the scouts; the hits should come."))
    age = x.age(k)
    if age and not up and age >= 34:
        bits.append(say(seed + "a", f"At {age}, though, age may be part of it.", f"He's {age}, which is a worry.",
                        f"He's {age}, and that can't be ignored.", f"Age could be catching up with him at {age}.",
                        f"At {age}, the question is whether he can bounce back.", f"He's {age}, and time isn't on his side."))
    elif age and up and age <= 25 and kind == "breakout":
        bits.append(say(seed + "a", f"He's {age}.", f"And he's only {age}.",
                        f"He's just {age}.", f"All this at {age}.", f"At {age}, he's only getting started.",
                        f"Not bad for {an(age)} {age}-year-old."))
    title = f"{x.name(k)}, {x.club(t)} {x.describe(k)}"
    return title, " ".join(b for b in bits if b)


def form_articles(x, c):
    """Who's excelling and who's struggling, against his career (x.career: a career year, the best or worst season
    of his career, an off year) and the breakouts with little career behind them, with what the sample size and the
    ratings say. The regular season after its first two weeks; one article an edition. [(article, head, body, score)]"""
    start, early = season_start(x)
    if not start or early or x.final or x.post or not x.stats.get("bat"):
        return []
    norms = c.get("norms") or {}
    up, down = [], []
    for k, st in list(x.stats["bat"].items()) + list(x.stats["pit"].items()):
        pit = x.is_pitcher(k)
        if (k in x.stats["pit"]) != pit:
            continue
        cr = x.career(k)
        v = x.value(k)
        if cr and cr["kind"] in ("best", "career year", "worst", "down"):
            gap = abs(cr["now"] - cr["before"]) / (0.8 if pit else 0.04)
            n = st["outs"] / 3 if pit else st["ab"]
            gap *= min(1.0, n / ((60 if x.role(k)[0] == "SP" else 30) if pit else 150))  # (a bigger sample counts more)
            if pit and x.role(k)[0] != "SP":
                gap *= 0.5  # (a reliever's few innings: half)
            (up if cr["kind"] in ("best", "career year") else down).append((gap * (0.5 + v), k, cr["kind"]))
            continue
        if cr is None:  # (little career before this season: a breakout?)
            tot = career_totals(x, k, pit)
            if (tot.get("outs", 0) >= 240) if pit else (tot.get("ab", 0) >= 300):
                continue
            g = x.stats.get("games", {}).get(st.team, 0) or 1
            norm = norms.get((x.year, int(x.db.teams.get(st.team, {}).get(4, 0))))
            plus = N.era_plus(st, norm) if pit else N.ops_plus(st, norm)
            if plus and (st.get("outs", 0) >= 1.0 * g if pit else st.get("ab", 0) >= 2.5 * g) and \
                    plus >= (150 if pit else 140):
                n = st["outs"] / 3 if pit else st["ab"]
                score = min(plus - 100, 100) / 30 * min(1.0, n / ((60 if x.role(k)[0] == "SP" else 30) if pit else 150))
                if pit and x.role(k)[0] != "SP":
                    score *= 0.5
                up.append((score * (0.5 + v), k, "breakout"))
    up.sort(reverse=True)
    down.sort(reverse=True)
    user = c.get("user")
    club = lambda k: (x.stats["bat"].get(k) or x.stats["pit"].get(k)).team

    def six(lst):  # (the best two of your club's first, then the rest)
        mine = [z for z in lst if club(z[1]) == user][:2]
        return (mine + [z for z in lst if z not in mine])[:6]
    top_up, top_down = six(up), six(down)
    if len(top_up) + len(top_down) < 4:
        return []
    used = set()
    some = max(x.stats.get("games", {}).values() or [0])
    total = max((season_length(x, t) for t in x.rec), default=162) or 162
    early_ = some < 0.3 * total
    pub = x.today or start
    blocks = [("p", pick(f"{x.year}{pub // 7}", "How this season compares with what these players have done before: "
                                                "the ones having career years, and the ones well off their norms.",
                         "Some players are off to the best starts of their careers; others can't find it. Here's who, "
                         "and whether it should last." if early_ else
                         "The players well above and well below what their careers say they are, and whether it "
                         "should last.",
                         "Who's well above his career norms, who's well below, and whether it will last.",
                         "This season against every season before it: the players far above and far below their usual "
                         "numbers.",
                         "Career years and lost years: the players furthest from their norms.",
                         "Some players are far better than their careers say; some are far worse. Here's who, and why."))]
    boxes = c.get("box") or {}
    # (who this story listed before, from the ledger: a callback when a player's back on it, either list)
    led = x.save.get("ledger")
    past = sorted(((int(d_), v) for d_, v in ((led or {}).get("form") or {}).items() if x.today - 42 <= int(d_) <= x.today - 6),
                  reverse=True)
    if led is not None and x.today:
        led.setdefault("form", {})[str(x.today)] = dict(up=[k for _, k, _ in top_up], down=[k for _, k, _ in top_down])
        led["dirty"] = True

    def callback(k, up_):
        for d_, v in past:
            weeks = max(1, round((x.today - d_) / 7))
            ago = "last week" if weeks == 1 else f"{N._num(weeks)} weeks ago"
            if k in v.get("up", []):
                return pick(f"{k}{d_}cb", f" He was on the excelling list {ago} too.",
                            f" {ago.capitalize()}, he was here as well.",
                            f" He made the excelling list {ago} as well.", f" Still rolling: he was here {ago}.",
                            f" It's not new: he was on this list {ago}.", f" Same as {ago}: he's still excelling.") if up_ else \
                    pick(f"{k}{d_}cb", f" {ago.capitalize()}, he was on the other list.",
                         f" Quite a turn: {ago}, we had him among the players excelling.",
                         f" What a change: {ago}, he was excelling.", f" {ago.capitalize()}, he was on the excelling list.",
                         f" He's come back down: {ago}, he was on the other list.",
                         f" {ago.capitalize()}, he was one of the hottest players around.")
            if k in v.get("down", []):
                return pick(f"{k}{d_}cb", f" {ago.capitalize()}, he was on the struggling list.",
                            f" Quite a turn: {ago}, we had him among the players struggling.",
                            f" What a change: {ago}, he was struggling.", f" He's turned it around since {ago}, when he was struggling.",
                            f" {ago.capitalize()}, he was on the other list.", f" From struggling {ago} to excelling now.") if up_ else \
                    pick(f"{k}{d_}cb", f" He was on this list {ago} too.", f" No change from {ago}.",
                         f" He was on the struggling list {ago} as well.", f" Still struggling: he was here {ago}.",
                         f" It's not new: he was on this list {ago}.", f" Same as {ago}: he's still struggling.")
        return ""

    def with_recent(item, k, up_):
        tail = recent_game(x, boxes, k, up_, f"{k}{x.today}") + callback(k, up_)
        if not tail:
            return item
        if isinstance(item, tuple):
            return item[:-1] + (item[-1] + tail,)
        return item + tail
    if top_up:
        top_up.sort(key=lambda z: z[1] != up[0][1])  # (the headline's first)
        blocks.append(("h", "Excelling"))
        blocks.append(("ol", [with_recent(form_item(x, k, kind, used, f"{k}{x.year}u"), k, True)
                              for _, k, kind in top_up]))
    if top_down:
        blocks.append(("h", "Struggling"))
        blocks.append(("ol", [with_recent(form_item(x, k, kind, used, f"{k}{x.year}d"), k, False)
                              for _, k, kind in top_down]))
    sd_ = f"{x.year}{(x.today or 0) // 7}fh"
    head = (pick(sd_, f"Hot starts and slow starts: {x.name(up[0][1])} leads the way",
                 f"{x.name(up[0][1])} heads the early risers", f"Off and running: {x.name(up[0][1])} and the fast starters",
                 f"Fast starters: {x.name(up[0][1])} and the rest", f"Fast and slow: {x.name(up[0][1])} leads the way",
                 f"Early risers and early sliders: {x.name(up[0][1])} on top")
            if early_ else
            pick(sd_, f"Who's excelling, who's struggling: {x.name(up[0][1])} leads the way",
                 f"Rolling and slumping: {x.name(up[0][1])} tops the list", f"{x.name(up[0][1])} leads the players "
                 "beating their norms", f"Above and below their norms: {x.name(up[0][1])} on top",
                 f"Hot and cold: {x.name(up[0][1])} leads the way", f"Ahead of the curve: {x.name(up[0][1])} leads the risers")) if top_up else ""
    head = head or "Who's struggling this season"
    players = [k for _, k, _ in top_up + top_down]
    teams = list(dict.fromkeys(club(k) for k in players))
    note_ = x.career_note(up[0][1], short=True)
    body = (f"{x.name(up[0][1])} is having " + (note_ if note_ and x.career(up[0][1])["kind"] in ("best", "career year", "bounce")
                                                 else "a breakout season") + "."
            if top_up else f"{x.name(top_down[0][1])} is struggling.")
    return [(("Form", head, "Career years and off years so far, against past seasons, and what the scouts see.", pub, teams,
              players, blocks), head, body, N.WEIGHTS["trade"] * 1.1)]


# ---- defense (the regular season, once a fifth of it is played) --------------------------------------------------
def team_defense(x):
    """{team: dict(g, e, h, bip, der, oaa)}: each club's errors (the line scores'), and how often its defense turns
    balls in play into outs (outs that aren't strikeouts, against those plus the hits it allowed: home runs count as
    in play, the save doesn't split them out), its outs above average against the league's rate on its balls in
    play. None before there's enough."""
    clubs = set(x.rec)
    games = [g for g in x.save["games"] if g["played"] and g["home"] in clubs and g["away"] in clubs]
    if x.post:
        reg = x.save.get("regular")
        games = [g for g in (reg or {}).get("games", []) if g["played"] and g["home"] in clubs and g["away"] in clubs]
    h, e, gp = collections.Counter(), collections.Counter(), collections.Counter()
    for g in games:
        h[g["home"]] += g["ah"]
        h[g["away"]] += g["hh"]
        e[g["home"]] += g["he"]
        e[g["away"]] += g["ae"]
        gp[g["home"]] += 1
        gp[g["away"]] += 1
    outs, so = collections.Counter(), collections.Counter()
    for k, st in x.stats.get("pit", {}).items():
        outs[st.team] += st.get("outs", 0)
        so[st.team] += st.get("so", 0)
    if not gp or min(gp.get(t, 0) for t in clubs) < 10:
        return None
    out = {}
    for t in clubs:
        bo = max(0, outs[t] - so[t])
        out[t] = dict(g=gp[t], e=e[t], h=h[t], bip=bo + h[t], bo=bo)
    lg = sum(v["bo"] for v in out.values()) / max(1, sum(v["bip"] for v in out.values()))
    for v in out.values():
        v["der"] = v["bo"] / v["bip"] if v["bip"] else lg
        v["oaa"] = round((v["der"] - lg) * v["bip"])
    out["_league"] = lg
    return out


def fielder_errors(x, c, t):
    """Your club's errors by fielder, from this season's box scores, once they cover most of its games (20 or more,
    and two of three): (games with box scores, games played, [(player, errors)] the most first) or None"""
    if t not in x.rec:
        return None
    gp = x.stats.get("games", {}).get(t, 0)
    n, e = 0, collections.Counter()
    for key_, bx in (c.get("box") or {}).items():
        if t not in key_[1:3] or N.day(key_[0]).year != x.year or "err" not in bx or (x.today and key_[0] > x.today):
            continue
        n += 1
        for k, m in bx["err"].get(t, []):
            if m:
                e[k] += m
    if n < 20 or n < 0.67 * gp or not e:
        return None
    return n, gp, sorted(e.items(), key=lambda z: (-z[1], x.name(z[0])))


def defense_articles(x, c):
    """Every club's defense ranked: outs above average, the rate of balls in play turned into outs and the errors,
    with a line on the best, the worst and your club. One article an edition, from a fifth of the season on."""
    start, early = season_start(x)
    if not start or x.post or x.final:
        return []
    total = max((season_length(x, t) for t in x.rec), default=162) or 162
    played = max(x.stats.get("games", {}).values() or [0])
    if played < 0.2 * total:
        return []
    d = team_defense(x)
    if not d:
        return []
    lg = d.pop("_league")
    ranked = sorted(x.rec, key=lambda t: -d[t]["oaa"])
    lge = sum(v["e"] for v in d.values()) / max(1, sum(v["g"] for v in d.values()))
    pub = x.today or start
    seed = f"{x.year}{pub // 7}def"
    items = []
    for i, t in enumerate(ranked):
        v = d[t]
        oaa = f"+{v['oaa']}" if v["oaa"] > 0 else str(v["oaa"])
        epg = v["e"] / max(1, v["g"])
        glove = best_glove(x, t, worst_=i >= len(ranked) - 5)
        items.append((f"{i + 1}. {x.full(t)}, {oaa} out{'s' if abs(v['oaa']) != 1 else ''} above average",
                      f"{round(100 * v['der'])}% of balls in play turned into outs; "
                      f"{v['e']} error{'s' if v['e'] != 1 else ''} ({epg:.2f} a game)." + (" " + glove if glove else "")))
    best, worst = ranked[0], ranked[-1]
    fewest = min(x.rec, key=lambda t: d[t]["e"] / max(1, d[t]["g"]))
    most = max(x.rec, key=lambda t: d[t]["e"] / max(1, d[t]["g"]))
    lead = [pick(seed, f"The {x.club(best)} have the best defense in baseball so far: {d[best]['oaa']} more outs than "
                       f"an average defense would have made on the same balls in play.",
                 f"No defense has been better than {x.poss(best)}, {d[best]['oaa']} outs above average.",
                 f"The {x.club(best)} lead the majors, turning {round(100 * d[best]['der'])}% of balls in play into "
                 "outs.",
                 f"The {x.club(best)} have the best defense in the majors: {d[best]['oaa']} outs above average.",
                 f"The best gloves belong to the {x.club(best)}, {d[best]['oaa']} outs better than average.",
                 f"Nobody turns balls into outs like the {x.club(best)}: {d[best]['oaa']} outs above average."),
            pick(seed + "w", f"The {x.club(worst)} are last, {abs(d[worst]['oaa'])} outs below average.",
                 f"At the bottom: the {x.club(worst)}, {abs(d[worst]['oaa'])} outs worse than average.",
                 f"{cap(x.poss(worst))} defense has cost them {abs(d[worst]['oaa'])} outs.",
                 f"The {x.club(worst)} bring up the rear, {abs(d[worst]['oaa'])} outs below average.",
                 f"Last in the majors: the {x.club(worst)}, {abs(d[worst]['oaa'])} outs below average.",
                 f"The {x.club(worst)} are the worst defense in baseball, {abs(d[worst]['oaa'])} outs below average.")]
    errs = (f"The {x.club(fewest)} make the fewest errors ({d[fewest]['e'] / max(1, d[fewest]['g']):.2f} a game) and "
            f"the {x.club(most)} the most ({d[most]['e'] / max(1, d[most]['g']):.2f}); the league averages "
            f"{lge:.2f}.")
    blocks = [("p", " ".join(lead) + " " + errs)]
    user = c.get("user")
    if user in d and user not in (best, worst):
        r = ranked.index(user) + 1
        v = d[user]
        blocks.append(("p", f"The {x.club(user)} rank {inning(r) if r <= 9 else N._ord(r)}, "
                            f"{abs(v['oaa'])} outs {'below' if v['oaa'] < 0 else 'above'} average, with {v['e']} error{'s' if v['e'] != 1 else ''}."))
    fe = fielder_errors(x, c, user)
    if fe:
        n, gp, rows = fe
        cover = "every game" if n >= gp else f"{N._num(n)} of their {N._num(gp)} games"
        who_ = listed([f"{x.name(k)} ({e_})" for k, e_ in rows[:5]])
        blocks.append(("p", pick(seed + "fe", f"{cap(x.poss(user))} errors by fielder, from the box scores of {cover}: {who_}.",
                                 f"Who's made {x.poss(user)} errors (the box scores of {cover}): {who_}.",
                                 f"{cap(x.poss(user))} errors, by fielder (the box scores of {cover}): {who_}.",
                                 f"The errors, fielder by fielder (the box scores of {cover}): {who_}.",
                                 f"Where {x.poss(user)} errors have come from (the box scores of {cover}): {who_}.")))
    blocks.append(("note", f"Outs above average: the outs a defense made on balls in play (outs that weren't "
                           f"strikeouts) against what the league's rate ({round(100 * lg)}%) would have made on the same "
                           "number; home runs count as balls in play."))
    blocks.append(("ol", items))
    head = pick(seed + "h", f"Defense rankings: the {x.club(best)} lead the majors",
                f"Who's catching the ball: the {x.club(best)} are on top, the {x.club(worst)} last",
                f"Defense check: {x.club(best)} best, {x.club(worst)} worst",
                f"The {x.club(best)} lead the majors in defense", f"Defense report: the {x.club(best)} on top",
                f"Glove work: the {x.club(best)} lead, the {x.club(worst)} trail")
    return [(("Defense", head, "Every club's defense: outs above average and errors.", pub, list(ranked), [], blocks),
             head, f"The {x.club(best)} lead the majors at {d[best]['oaa']} outs above average.", N.WEIGHTS["trade"] * 0.9)]


def best_glove(x, t, worst_=False):
    """the club's best defender among its regulars, by the save's fielding and range ("Best glove: Coco Crisp, CF."), or
    for a club near the bottom its weakest ("Weak spot: Gary Sheffield, RF."); "" without the ratings"""
    fr = x.save.get("fielding") or {}
    G = x.stats.get("games", {}).get(t, 0) if x.stats else 0
    regs = [k for k, st in (x.stats.get("bat") or {}).items() if st.team == t and not x.is_pitcher(k) and k in fr
            and st.get("ab", 0) >= 2.2 * max(G, 1) and x.db.pos(k) != "DH"]
    if not regs:
        return ""
    at_ = lambda k: x.role(k)[0] if x.role(k)[0] in ("C", "1B", "2B", "3B", "SS", "LF", "CF", "RF") else x.db.pos(k)
    score = lambda k: fr[k][0] + fr[k][1] + (fr[k][2] / 2 if at_(k) in ("C", "SS", "3B", "RF") else 0)
    if worst_:
        k = min(regs, key=score)
        return f"Weak spot: {x.name(k)}, {at_(k)}." if fr[k][0] <= 50 else ""
    k = max(regs, key=score)
    return f"Best glove: {x.name(k)}, {at_(k)}." if fr[k][0] >= 70 else ""


# ---- the All-Star Game: the rosters the week before, the game once it's played ------------------------------------
def all_star_articles(x, c):
    """The All-Star rosters (the starters by position, the DH, the pitchers and reserves, each with his line, and
    which clubs sent the most), in the ten days before the game; the game's story once it's played (the line score,
    the result, your club's All-Stars). [(article, head, body, score, the game or None)]"""
    teams = x.save.get("all_stars") or {}
    games = c.get("all_star") or []
    if not teams or not games:
        return []
    g = games[0]
    today = x.today or 0
    out = []
    league = lambda t: 0 if str(x.db.teams.get(t, {}).get(2, "")).startswith("AL") else 1
    big = len(x.db.franchises)
    on = {k: x.db.franchises[i] for i, ks in x.save["rosters"].items() if i < big for k in ks}
    user = c.get("user")
    names = ("American League", "National League")
    seed = f"{x.year}as"

    def who(k):
        t = on.get(k)
        ln = ", ".join(z for z in (x.short_line(k), x.plus_now(k)) if z)
        return f"{x.name(k)}, {x.club(t)}" + (f" ({ln})" if ln else "") if t else x.name(k) + (f" ({ln})" if ln else "")
    nxt = min((h["day"] for h in x.save["games"] if not h["played"]), default=None)  # (the clubs' next game)
    if not g["played"] and today < g["day"] and (g["day"] - today <= 10 or nxt is None or nxt >= g["day"]):
        blocks = []
        count = collections.Counter(on.get(k) for lg in teams.values() for k in
                                    [k for _, k in lg["starters"]] + ([lg["dh"]] if lg["dh"] else []) + lg["rest"])
        count.pop(None, None)
        top = count.most_common(3)
        mine = [k for lg in teams.values() for k in [k for _, k in lg["starters"]] + ([lg["dh"]] if lg["dh"] else [])
                + lg["rest"] if on.get(k) == user]
        lead = pick(seed, f"The rosters are set for the All-Star Game on {N.day(g['day']).strftime('%A, %B')} "
                          f"{N.day(g['day']).day}.",
                    f"The All-Star Game is {N.day(g['day']).strftime('%B')} {N.day(g['day']).day}, and here's who's "
                    "going.",
                    "Here are the All-Stars.",
                    "The All-Star rosters are out.", f"The {x.year} All-Stars are set.",
                    f"The All-Star teams are in, with the game set for {N.day(g['day']).strftime('%B')} {N.day(g['day']).day}.")
        if top:
            lead += " " + pick(seed + "t", f"The {x.club(top[0][0])} lead the way with {N._num(top[0][1])} All-Stars.",
                               f"No club sent more than the {x.club(top[0][0])}, with {N._num(top[0][1])}.",
                               f"The {x.club(top[0][0])} have the most, {N._num(top[0][1])}.",
                               f"The {x.club(top[0][0])} sent {N._num(top[0][1])}, the most of any club.",
                               f"With {N._num(top[0][1])}, the {x.club(top[0][0])} have more All-Stars than anyone.",
                               f"Leading all clubs: the {x.club(top[0][0])}, with {N._num(top[0][1])}.")
        if user in x.rec and top and top[0][0] == user:
            lead += " " + pick(seed + "m", f"They are {listed([x.name(k) for k in mine])}.",
                               f"{cap(x.city(user))}'s {N._num(len(mine))}: {listed([x.name(k) for k in mine])}.",
                               f"The {x.club(user)} are sending {listed([x.name(k) for k in mine])}.",
                               f"Representing the {x.club(user)}: {listed([x.name(k) for k in mine])}.",
                               f"From the {x.club(user)}: {listed([x.name(k) for k in mine])}.",
                               f"{listed([x.name(k) for k in mine])} will represent the {x.club(user)}.")
        elif user in x.rec:
            lead += " " + (f"The {x.club(user)} have {N._num(len(mine))}: {listed([x.name(k) for k in mine])}."
                           if len(mine) > 1 else f"{x.name(mine[0])} is the {x.club(user)}' lone All-Star."
                           if mine and x.club(user).endswith(("s", "Sox")) else
                           f"{x.name(mine[0])} represents the {x.club(user)}." if mine else
                           f"The {x.club(user)} didn't get anyone in.")
        blocks.append(("p", lead))
        for lg in (0, 1):
            tm = teams.get(lg)
            if not tm:
                continue
            blocks.append(("h", names[lg]))
            starters = [f"{p}: {who(k)}" for p, k in tm["starters"]] + ([f"DH: {who(tm['dh'])}"] if tm["dh"] else [])
            blocks.append(("h3", "Starters"))
            blocks.append(("ul", starters))
            pit = [k for k in tm["rest"] if x.is_pitcher(k)]
            res = [k for k in tm["rest"] if not x.is_pitcher(k)]
            if pit:
                blocks.append(("h3", "Pitchers"))
                blocks.append(("ul", [who(k) for k in pit]))
            if res:
                blocks.append(("h3", "Reserves"))
                blocks.append(("ul", [who(k) for k in res]))
        head = pick(seed + "h", "The All-Star rosters", f"Meet the {x.year} All-Stars", "Who's going to the All-Star Game",
                    "The All-Stars are set", f"Your {x.year} All-Stars", "The Midsummer Classic rosters")
        players = [k for lg in teams.values() for k in [k for _, k in lg["starters"]] + lg["rest"] +
                   ([lg["dh"]] if lg["dh"] else [])]
        out.append((("All-Star Game", head, "Every All-Star, with the starters by position.", today,
                     [t for t, _ in top], players, blocks), head,
                    f"The {x.club(top[0][0])} lead with {N._num(top[0][1])}." if top else "The rosters are set.",
                    N.WEIGHTS["all_star"] * 0.8, None))
    if g["played"]:
        hw = g["hr"] > g["ar"]
        win_t, lose_t = (g["home"], g["away"]) if hw else (g["away"], g["home"])
        wl, ll = league(win_t), league(lose_t)
        hi, lo = max(g["hr"], g["ar"]), min(g["hr"], g["ar"])
        wh, lh = (g["hh"], g["ah"]) if hw else (g["ah"], g["hh"])
        extra = f" in {g['innings']} innings" if g["innings"] > 9 else ""
        W, L = names[wl], names[ll]
        blocks = [("line", g)]
        lede = pick(seed + "g", f"The {W} beat the {L} {hi}-{lo}{extra} in the All-Star Game.",
                    f"The {W} won the All-Star Game, {hi}-{lo}{extra}.",
                    f"It was the {W}'s night: {hi}-{lo}{extra} over the {L}.",
                    f"The {W} took the All-Star Game, {hi}-{lo}{extra}, over the {L}.",
                    f"Bragging rights go to the {W}, which beat the {L} {hi}-{lo}{extra}.",
                    f"The {W} came out on top in the All-Star Game, beating the {L} {hi}-{lo}{extra}.")
        more = []
        if lo == 0:
            more.append(pick(seed + "s", f"The {W}'s pitchers didn't allow a run.", f"The {L} were shut out.",
                             f"The {L}'s stars never scored.",
                             f"The {L} never got on the board.", f"The {W} pitched a shutout.",
                             f"Nobody from the {L} crossed the plate."))
        if lh <= 4:
            more.append(f"The {L} managed only {N._num(lh)} hit{'s' if lh != 1 else ''}.")
        elif wh >= 12:
            more.append(f"The {W} banged out {wh} hits.")
        if hi - lo == 1:
            more.append(pick(seed + "c", "It was close until the end.", "It came down to the final outs.",
                             "It went down to the wire.", "It was tight until the end.", "Nobody pulled away.",
                             "It was close all the way."))
        # how it went, from the line score: who scored first, the go-ahead inning
        wl_line = g["hline"] if hw else g["aline"]
        ll_line = g["aline"] if hw else g["hline"]
        a = b = 0
        ahead_since = None
        for i in range(min(len(wl_line), len(ll_line))):
            for side in (0, 1):  # (the visitors bat first)
                if (side == 0) == (not hw):
                    a += wl_line[i]
                else:
                    b += ll_line[i]
            if a > b and ahead_since is None:
                ahead_since = i + 1
            elif a <= b:
                ahead_since = None
        if ahead_since and ahead_since > 1 and hi - lo <= 3:
            more.append(pick(seed + "a", f"The {W} went ahead for good in the {inning(ahead_since)}.",
                             f"The winning runs came in the {inning(ahead_since)}.",
                             f"The {W} took the lead in the {inning(ahead_since)} and kept it.",
                             f"The {W} grabbed the lead in the {inning(ahead_since)} and never gave it back.",
                             f"From the {inning(ahead_since)} on, the {W} led.",
                             f"The go-ahead runs scored in the {inning(ahead_since)}."))
        blocks.append(("p", " ".join([lede] + more)))
        starters = {k for lg in teams.values() for _, k in lg["starters"]} | {lg["dh"] for lg in teams.values()}
        if user in x.rec:
            mine = [k for lg in teams.values() for k in [k for _, k in lg["starters"]] + ([lg["dh"]] if lg["dh"] else [])
                    + lg["rest"] if on.get(k) == user]
            if mine:
                st_ = [k for k in mine if k in starters]
                blocks.append(("p", f"The {x.club(user)} sent {listed([x.name(k) for k in mine])}" +
                               ("." if not st_ else ", who started." if len(mine) == len(st_) == 1 else
                                "; both started." if len(mine) == len(st_) == 2 else "; all of them started." if
                                len(mine) == len(st_) else f"; {listed([x.last(k) for k in st_])} started.")))
        head = f"{('AL', 'NL')[wl]} wins the All-Star Game, {hi}-{lo}"
        dek_ = pick(seed + "dk", "How the Midsummer Classic was won.", "The game, and who stood out.",
                    f"The {('American', 'National')[wl]} League takes this year's game.",
                    "The stars, the big plays and the final.", "How it went, and who starred.",
                    f"The {('American', 'National')[wl]} League wins the Midsummer Classic.")
        out.append((("All-Star Game", head, dek_, g["day"], [], [k for lg in teams.values() for k in lg["rest"]],
                     blocks), head, "", 0, g))
    return out


# ---- power rankings: every club, first to worst, with a word on each (the regular season, from a tenth of it) ------
def power_rankings(x, c):
    """Every club ranked by its record (regressed toward .500), its run differential (the wins it says they've
    earned) and the last ten games, with last week's rank, the move since, and a few sentences on each: where it stands,
    what's driving it (its offense or pitching against the majors), luck (the record against the run differential), a
    streak, a key player hurt, and what's next on the schedule. One article an edition."""
    start, early = season_start(x)
    if not start or x.post or x.final:
        return []
    clubs = list(x.rec)
    games = sorted((g for g in x.save["games"] if g["played"] and g["home"] in x.rec and g["away"] in x.rec),
                   key=lambda g: g["day"])
    upcoming_ = sorted((g for g in x.save["games"] if not g["played"]), key=lambda g: (g["day"], g.get("dh", 1)))
    probs = N.probable_pitchers(x.save, c.get("box") or {}, upcoming_[:60], {h["player"] for h in x.save.get("hurt", [])},
                                ahead=1)
    total = max((season_length(x, t) for t in clubs), default=162) or 162
    played_n = collections.Counter()
    for g in games:
        played_n[g["home"]] += 1
        played_n[g["away"]] += 1
    if not games or min(played_n.get(t, 0) for t in clubs) < max(8, total // 12):
        return []
    today = x.today or games[-1]["day"]

    def table(upto):
        w, l, rs, ra = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
        form = collections.defaultdict(list)
        for g in games:
            if g["day"] > upto:
                break
            for me, them, mr, tr in ((g["home"], g["away"], g["hr"], g["ar"]), (g["away"], g["home"], g["ar"], g["hr"])):
                rs[me] += mr
                ra[me] += tr
                won = mr > tr
                (w if won else l)[me] += 1
                form[me].append(won)
        out = {}
        for t in clubs:
            gp = w[t] + l[t]
            if not gp:
                return None
            pyth = rs[t] ** 1.83 / max(1, rs[t] ** 1.83 + ra[t] ** 1.83)
            last10 = form[t][-10:]
            # (the record and the run differential pulled toward .500 the fewer the games; the last ten, a little)
            pull = 10 / (gp + 10)
            score = 0.5 * (w[t] + 10) / (gp + 20) + 0.42 * (pyth * (1 - pull) + 0.5 * pull) + \
                0.08 * (sum(last10) / max(1, len(last10)))
            out[t] = dict(w=w[t], l=l[t], rs=rs[t], ra=ra[t], pyth=pyth, form=form[t], score=score)
        ranked = sorted(clubs, key=lambda t: -out[t]["score"])
        for i, t in enumerate(ranked):
            out[t]["rank"] = i + 1
        return out
    now = table(today)
    if not now:
        return []
    week_ago = table(today - 7)
    ranked = sorted(clubs, key=lambda t: now[t]["rank"])
    rs_rank = {t: 1 + sum(1 for o in clubs if now[o]["rs"] / max(1, now[o]["w"] + now[o]["l"]) >
                          now[t]["rs"] / max(1, now[t]["w"] + now[t]["l"])) for t in clubs}
    ra_rank = {t: 1 + sum(1 for o in clubs if now[o]["ra"] / max(1, now[o]["w"] + now[o]["l"]) <
                          now[t]["ra"] / max(1, now[t]["w"] + now[t]["l"])) for t in clubs}
    seedw = f"{x.year}{today // 7}pr"
    used = set()

    over = not sum(x.left.values()) and not x.post  # (the last rankings: nothing about what's still to come)
    ahead = re.compile(r"may be coming|may not last|give-back|Expect some|may be ahead|should come|and counting|"
                       r"If they make a move|won't help|They'll be without")

    def say(sd, *opts):  # (each way of saying a thing once, by its place in the list, until they're all used)
        if over:
            opts = [o for o in opts if not ahead.search(o)] or opts
        n = zlib.crc32(f"{seedw}{sd}{len(used)}".encode())
        idx = [(n + i) % len(opts) for i in range(len(opts))]
        free = [i for i in idx if (sd, i) not in used]
        if not free:
            used.difference_update({(sd, i) for i in range(len(opts))})
            free = idx
        used.add((sd, free[0]))
        return opts[free[0]]
    hurt = {}
    for h in x.save.get("hurt") or []:
        if h.get("days", 0) >= 10:
            hurt[h["player"]] = h["days"]
    big = len(x.db.franchises)
    on = {k: x.db.franchises[i] for i, ks in x.save["rosters"].items() if i < big for k in ks}
    placed = x.save.get("placed") or {}
    # each club's best player this week: his line now against the week's backup (players of the week's)
    wk_lines, wk_who = {}, {}
    wb = x.save.get("week")
    if wb and today - max((g["day"] for g in wb["games"] if g["played"]), default=0) > 8:
        wb = None  # (longer than a week)
    if wb:
        then = N.season_stats(wb, x.db) or {"bat": {}, "pit": {}}
        if then.get("year") == x.year and not then.get("last_season"):
            best = {}
            for k, st in x.stats.get("bat", {}).items():
                d = collections.Counter(st)
                d.subtract(then["bat"].get(k, collections.Counter()))
                if d["ab"] >= 12:
                    score = (d["h"] + 1.5 * d["hr"]) / d["ab"]
                    if score >= 0.45 and score > best.get(st.team, (0,))[0]:
                        avg, hr = N.rate3(d["h"] / d["ab"]), d["hr"]
                        hrs = f"{N._num(hr)} homer{'s' if hr != 1 else ''}"
                        best[st.team] = (score, (
                            f"{x.name(k)} hit {avg} this week" + (f" with {hrs}." if hr else "."),
                            f"{x.name(k)} was hot this week: {d['h']} hits in {d['ab']} at-bats"
                            + (f", {N._num(hr)} of them homers." if hr >= 2 else "."),
                            f"{x.name(k)} carried the offense, hitting {avg}" + (f" with {hrs}." if hr else "."),
                            f"{x.name(k)} had a big week: {d['h']} for {d['ab']}" + (f" and {hrs}." if hr else "."),
                            f"{x.name(k)} couldn't miss this week ({avg}" + (f", {hrs})." if hr else ")."),
                            f"The hot bat belongs to {x.name(k)}, {avg} over the last week" + (f" with {hrs}." if hr
                                                                                               else ".")), k)
            for k, st in x.stats.get("pit", {}).items():
                d = collections.Counter(st)
                d.subtract(then["pit"].get(k, collections.Counter()))
                if d["outs"] >= 30 and st.team not in best:
                    era = 27 * d["er"] / d["outs"]
                    if era <= 1.5:
                        ers = f"{N._num(d['er'])} earned run{'s' if d['er'] != 1 else ''}"
                        best[st.team] = (1, (f"{x.name(k)} allowed {ers} in {ip(d['outs'])} innings this week.",
                                             f"{x.name(k)} was sharp this week, {an(f'{era:.2f}')} {era:.2f} ERA over "
                                             f"{ip(d['outs'])} innings.",
                                             f"{x.name(k)} was in command this week: {ers} in {ip(d['outs'])} innings.",
                                             f"On the mound, {x.name(k)} was the story: {ip(d['outs'])} innings, {ers}.",
                                             f"{x.name(k)} shut down opposing hitters this week ({era:.2f} ERA)."), k)
            wk_lines = {t: v_[1] for t, v_ in best.items()}
            wk_who = {t: v_[2] for t, v_ in best.items() if len(v_) > 2}
    # each club's units: runs a game, the rotation's and the bullpen's ERA (by role), their ranks in the majors, the
    # last ten's runs, its best hitter and starter, and its weakest spot
    units = {}
    rotation = {k for sf in (x.save.get("staff") or {}).values() for k in sf.get("rotation", ())}

    def starter(k, st_):  # (in a rotation now, by the save; else by his innings an outing)
        return k in rotation or st_.get("outs", 0) >= 12 * max(1, st_.get("g", 1))
    for t in clubs:
        gp_ = now[t]["w"] + now[t]["l"]
        so, ro = collections.Counter(), collections.Counter()
        for k, st_ in x.stats.get("pit", {}).items():
            if st_.team == t:
                (so if starter(k, st_) else ro).update({"er": st_.get("er", 0), "outs": st_.get("outs", 0)})
        rot = 27 * so["er"] / so["outs"] if so["outs"] >= 3 * gp_ else None
        pen = 27 * ro["er"] / ro["outs"] if ro["outs"] >= 1.5 * gp_ else None  # (too few innings: no rank)
        lastg = [g for g in games if t in (g["home"], g["away"])][-10:]
        lf = sum(g["hr"] if g["home"] == t else g["ar"] for g in lastg)
        la = sum(g["ar"] if g["home"] == t else g["hr"] for g in lastg)
        bats = [k for k, st_ in x.stats.get("bat", {}).items() if st_.team == t and st_.get("ab", 0) >= 2 * gp_]
        arms = [k for k, st_ in x.stats.get("pit", {}).items() if st_.team == t and starter(k, st_)
                and st_.get("outs", 0) >= 2 * gp_]
        # (who's carrying them: by how he's played, OPS+ or ERA+ and the time he's played)
        hit = max(bats, key=lambda q: (x.plus(x.stats["bat"][q], False) or 90) * x.stats["bat"][q]["ab"] ** 0.5,
                  default=None)
        arm = max(arms, key=lambda q: (x.plus(x.stats["pit"][q], True) or 90) * x.stats["pit"][q]["outs"] ** 0.5,
                  default=None)
        need = x.needs(t)
        hole = None
        if need and need[0] not in ("SP", "RP", "LSP", "LRP", "CL"):
            mates = [k for k in bats if x.role(k)[0] == need[0]]
            hole = (need[0], max(mates, key=lambda q: x.stats["bat"][q].get("ab", 0), default=None))
        units[t] = dict(rpg=now[t]["rs"] / max(1, gp_), rot_era=rot, pen_era=pen, l10=(lf, la), hitter=hit,
                        starter=arm, hitter_v=x.value(hit) if hit else 0, starter_v=x.value(arm) if arm else 0,
                        hole=hole)
    for key_, field, low in (("off_rank", "rpg", False), ("rot_rank", "rot_era", True), ("pen_rank", "pen_era", True)):
        have = [t for t in clubs if units[t][field] is not None]
        for t in have:  # (ties share a rank)
            units[t][key_] = 1 + sum(1 for o in have if (units[o][field] < units[t][field] if low else
                                                         units[o][field] > units[t][field]))
        for t in clubs:
            if units[t][field] is None:
                units[t][key_] = (len(clubs) + 1) // 2  # (unranked: in the middle, never the best or worst)
                units[t][field] = 0.0
    items = []
    for t in ranked:
        v = now[t]
        r = v["rank"]
        prev = week_ago[t]["rank"] if week_ago else None
        rec = f"{v['w']}-{v['l']}"
        gp = v["w"] + v["l"]
        The = f"The {x.club(t)}"
        diff = v["rs"] - v["ra"]
        dtxt = f"+{diff}" if diff > 0 else str(diff)
        wk = [won for g, won in zip([g for g in games if t in (g["home"], g["away"])], v["form"]) if g["day"] > today - 7]
        ww, wl = sum(wk), len(wk) - sum(wk)
        moved = (prev - r) if prev else 0
        st = x.standing(t)
        bits = []
        u = units[t]
        rk = lambda n: inning(n) if n <= 9 else N._ord(n)
        last = v["form"][-10:]
        lw, ll_ = sum(last), len(last) - sum(last)
        lf, la = u["l10"]
        # 1. form: the last ten (and the move in the rankings)
        if moved >= 3:
            m_ = N._num(moved)
            if lw >= 6:
                bits.append(say("up", f"Up {m_} spots on {an(lw)} {lw}-{ll_} run over their last ten" +
                                      (f", outscoring opponents {lf}-{la}." if lf > la else "."),
                                f"They climb {m_} after going {lw}-{ll_} in their last ten.",
                                f"{cap(an(lw))} {lw}-{ll_} stretch moves them up {m_} places.",
                                f"Up from No. {prev}, thanks to {an(lw)} {lw}-{ll_} run.",
                                f"A big week: {ww}-{wl}, and up {m_} spots." if ww > wl + 1 else
                                f"Up {m_} spots; the {lw}-{ll_} run over their last ten did it.",
                                f"Moving the right way: {lw}-{ll_} in their last ten, up {m_}.",
                                f"{cap(m_)} spots higher than last week after {an(lw)} {lw}-{ll_} run.",
                                f"{cap(an(lw))} {lw}-{ll_} run lifts them {m_} spots."))
            else:  # (a so-so run: they rose because others fell)
                bits.append(say("upmeh", f"Up {m_} to No. {r}, more from others' slides than their own {lw}-{ll_} run.",
                                f"They move up {m_} at {lw}-{ll_} over the last ten, mostly because others fell.",
                                f"Up {m_} spots, though {lw}-{ll_} in the last ten is nothing special.",
                                f"{cap(an(lw))} {lw}-{ll_} run is enough to climb {m_} this week.",
                                f"They rise {m_} spots by holding steady ({lw}-{ll_}) while others stumbled.",
                                f"{cap(an(lw))} {lw}-{ll_} stretch moves them up {m_}, with help from the clubs around them."))
        elif moved <= -3:
            bits.append(say("down", f"Down {N._num(-moved)} after {an(lw)} {lw}-{ll_} run over their last ten, outscored "
                                    f"{la}-{lf}." if la > lf else f"Down {N._num(-moved)} after going {lw}-{ll_} in "
                                                                  "their last ten.",
                            f"{cap(an(lw))} {lw}-{ll_} stretch drops them {N._num(-moved)} spots.",
                            f"They slip {N._num(-moved)} places on {an(lw)} {lw}-{ll_} run.",
                            f"Down from No. {prev} after going {lw}-{ll_} in their last ten.",
                            f"A rough week ({ww}-{wl}) costs them {N._num(-moved)} spots." if wl > ww else
                            f"They fall {N._num(-moved)} spots; {lw}-{ll_} over the last ten won't cut it.",
                            f"Heading the wrong way: {lw}-{ll_} in their last ten, down {N._num(-moved)}.",
                            f"{N._num(-moved).capitalize()} spots lower than last week after {an(lw)} {lw}-{ll_} run.",
                            f"{cap(an(lw))} {lw}-{ll_} skid knocks them down {N._num(-moved)}." if lw <= 4 else
                            f"Others passed them: down {N._num(-moved)} despite going {lw}-{ll_}."))
            if lw >= 5:  # (not a bad run: others passed them)
                bits[-1] = say("downmeh", f"Down {N._num(-moved)} despite going {lw}-{ll_}; others passed them.",
                               f"They didn't play badly ({lw}-{ll_} in the last ten), but others played better: down "
                               f"{N._num(-moved)}.",
                               f"{lw}-{ll_} over the last ten, and still down {N._num(-moved)} as the clubs below got hot.",
                               f"Down {N._num(-moved)} to No. {r}, more from the clubs around them than their own play.",
                                f"Down {N._num(-moved)}, but not for lack of trying: they went {lw}-{ll_}.",
                                f"They slip {N._num(-moved)} to No. {r} even at {lw}-{ll_}; others just played better.")
        elif r == 1:
            bits.append(say("top", f"{The} are the best team in baseball, {st}, with a {dtxt} run differential.",
                            f"Nobody has been better: {rec}, and {lw}-{ll_} over the last ten.",
                            f"Still the team to beat, {st}.",
                            f"Nobody is close: {rec}, a {dtxt} run differential." if diff > 0 else
                            f"Still on top at {rec}.",
                            f"The class of the league at {rec}, {lw}-{ll_} in their last ten.",
                            f"Everyone else is chasing them: {rec}, {st}.",
                            f"No. 1 again, and it isn't close." if prev == 1 else f"New at No. 1, at {rec}.",
                            f"{rec} and {lw}-{ll_} over the last ten; the top spot is theirs.",
                            f"Until somebody knocks them off, it's the {x.club(t)} and everyone else.",
                            f"The standard everyone's measured against: {rec}."))
        elif lw >= 7 or lw <= 3:
            bits.append(say("hot" if lw >= 7 else "cold",
                            *((f"They're {lw}-{ll_} in their last ten" + (f", outscoring opponents {lf}-{la}."
                                                                          if lf > la else "."),
                               f"Hot lately: {lw}-{ll_} over the last ten.",
                               f"Winners of {N._num(lw)} of their last ten.",
                               f"Playing their best ball right now, {lw}-{ll_} over the last ten.",
                               f"{lw}-{ll_} in their last ten games; something's working.",
                               f"The last ten went well: {lw}-{ll_}.",
                               f"They've been rolling lately ({lw}-{ll_} in the last ten).",
                               f"Few clubs are playing better: {lw}-{ll_} in the last ten.",
                               f"The momentum is real, {lw}-{ll_} in their last ten.") if lw >= 7 else
                              (f"They're {lw}-{ll_} in their last ten, outscored {la}-{lf}." if la > lf else
                               f"They're {lw}-{ll_} in their last ten.",
                               f"Cold lately: {lw}-{ll_} over the last ten.",
                               f"Just {N._num(lw)} win{'s' if lw != 1 else ''} in their last ten." if lw else "No wins in their last ten.",
                               f"A rough stretch: {lw}-{ll_} in the last ten.",
                               f"Wins have been hard to find: {lw}-{ll_} over the last ten.",
                               f"The last ten games ({lw}-{ll_}) are cause for concern.",
                               f"They've stalled, going {lw}-{ll_} in their last ten.",
                               f"Something has to change: {lw}-{ll_} in the last ten.",
                               f"It's been a grind lately, {lw}-{ll_} over the last ten."))))
        else:
            bits.append(say("mid", f"{The} are {rec}, {st}.", f"At {rec}, they're {st}.", f"They sit {st} at {rec}.",
                            f"Holding steady at No. {r}." if prev == r else f"About where they were, {rec} and {st}.",
                            f"{lw}-{ll_} in their last ten, {st}.",
                            f"Treading water: {rec}, {lw}-{ll_} over the last ten." if lw in (4, 5, 6) and abs(v["w"] - v["l"]) <= 3 else
                            f"They're {st} at {rec}.",
                            f"A quiet week ({ww}-{wl}) leaves them {st}." if ww + wl else f"At {rec}, they're {st}.",
                            f"Not much movement: {rec}, {st}."))
        # 2. the strength: the best of offense, rotation and bullpen, with its numbers and who's carrying it
        best_u = min(("off", u["off_rank"]), ("rot", u["rot_rank"]), ("pen", u["pen_rank"]), key=lambda z: z[1])
        worst_u = max(("off", u["off_rank"]), ("rot", u["rot_rank"]), ("pen", u["pen_rank"]), key=lambda z: z[1])
        hit, arm = u["hitter"], u["starter"]
        hl = f"{x.name(hit)} ({x.short_line(hit)})" if hit is not None and x.short_line(hit) else ""
        al = f"{x.name(arm)} ({x.short_line(arm)})" if arm is not None and x.short_line(arm) else ""
        if best_u[1] <= 10 or r <= 10:
            if best_u[0] == "off":
                bits.append(say("s_off", f"The offense drives it: {u['rpg']:.1f} runs a game, {rk(u['off_rank'])} in the "
                                         "majors" + (f", led by {hl}." if hl else "."),
                                f"They score {u['rpg']:.1f} runs a game ({rk(u['off_rank'])} in the majors)"
                                + (f", with {hl} leading the way." if hl else "."),
                                (f"{hl} anchors a lineup that's {rk(u['off_rank'])} in runs." if hl else
                                 f"The lineup is {rk(u['off_rank'])} in the majors in runs."),
                                f"They can hit: {u['rpg']:.1f} runs a game, {rk(u['off_rank'])} in the majors.",
                                (f"{hl} leads an offense that's {rk(u['off_rank'])} in runs." if hl else
                                 f"Only {N._num(u['off_rank'] - 1)} clubs score more." if u['off_rank'] > 2 else
                                 "Only one club scores more." if u['off_rank'] == 2 else
                                 "Nobody scores more."),
                                *([f"Pitchers don't enjoy this lineup ({u['rpg']:.1f} runs a game, "
                                   f"{rk(u['off_rank'])})" + (f"; {hl} is the main reason." if hl else "."),
                                   f"Runs come easily: {u['rpg']:.1f} a game" +
                                   (f", with {hl} in the middle of it." if hl else f", {rk(u['off_rank'])}.")]
                                  if u['off_rank'] <= 6 else
                                  [f"The lineup does its part ({u['rpg']:.1f} runs a game, {rk(u['off_rank'])})"
                                   + (f", led by {hl}." if hl else ".")])))
            elif best_u[0] == "rot":
                bits.append(say("s_rot", f"The rotation carries them: {an(u['rot_era'])} {u['rot_era']:.2f} ERA, {rk(u['rot_rank'])} in "
                                         "the majors" + (f", with {al} at the front." if al else "."),
                                f"Starting pitching is the strength ({u['rot_era']:.2f} ERA, {rk(u['rot_rank'])})"
                                + (f", led by {al}." if al else "."),
                                (f"{al} leads a rotation that's {rk(u['rot_rank'])} in ERA." if al else
                                 f"The rotation is {rk(u['rot_rank'])} in ERA."),
                                f"The starters keep them in games ({u['rot_era']:.2f} ERA, {rk(u['rot_rank'])})"
                                + (f", none more than {al}." if al else "."),
                                f"It starts with the rotation, {rk(u['rot_rank'])} in the majors at {u['rot_era']:.2f}"
                                + (f"; {al} has been the ace." if al else "."),
                                (f"{al} sets the tone for a staff that's {rk(u['rot_rank'])} in starters' ERA." if al
                                 else f"Their starters rank {rk(u['rot_rank'])} in ERA."),
                                f"Pitching wins here: the rotation's {u['rot_era']:.2f} ERA is {rk(u['rot_rank'])}"
                                + (f", with {al} leading it." if al else ".")))
            else:
                bits.append(say("s_pen", f"The bullpen has been the difference: {an(u['pen_era'])} {u['pen_era']:.2f} ERA, "
                                         f"{rk(u['pen_rank'])} in the majors.",
                                f"They win the late innings; the bullpen's {u['pen_era']:.2f} ERA is "
                                f"{rk(u['pen_rank'])} in the majors.",
                                f"Relief pitching is the strength ({u['pen_era']:.2f} ERA, {rk(u['pen_rank'])}).",
                                f"Leads are safe with this bullpen: {an(u['pen_era'])} {u['pen_era']:.2f} ERA, "
                                f"{rk(u['pen_rank'])}.",
                                f"The relievers have been lights-out ({u['pen_era']:.2f} ERA, {rk(u['pen_rank'])})."
                                if u['pen_rank'] <= 5 else
                                f"The relievers have done their job ({u['pen_era']:.2f} ERA, {rk(u['pen_rank'])}).",
                                f"Get them a lead after six and it usually holds; the pen is {rk(u['pen_rank'])} "
                                f"in ERA.",
                                f"The bullpen ({u['pen_era']:.2f} ERA) ranks {rk(u['pen_rank'])} in the majors."))
        elif hl or al:
            star = hl if (u["hitter_v"] >= u["starter_v"] and hl) or not al else al
            nm_, ln_ = star.split(" (")[0], star.split(" (")[1][:-1]
            bits.append(say("bright", f"{star} has been the bright spot.", f"{star} is about all that's gone right.",
                            f"Give {nm_} credit ({ln_}); he's done his part.",
                            f"{nm_} ({ln_}) is holding up his end.",
                            f"Don't blame {nm_} ({ln_}).",
                            f"{nm_} ({ln_}) deserves better than this.",
                            f"The one constant: {star}.",
                            f"It isn't {nm_}{chr(39) if nm_.endswith('s') else chr(39) + 's'} fault ({ln_}).",
                            f"{nm_} ({ln_}) has kept them afloat.",
                            f"At least {nm_} is producing ({ln_}).",
                            f"{nm_} ({ln_}) is doing all he can."))
        # 3. the weakness: the worst unit when it's among the majors' worst, else a hole at a position
        if worst_u[1] >= 20 and worst_u[0] != best_u[0]:
            if worst_u[0] == "off":
                bits.append(say("w_off", f"The problem is scoring: {u['rpg']:.1f} runs a game, {rk(u['off_rank'])} in "
                                         "the majors.",
                                f"The lineup holds them back ({u['rpg']:.1f} runs a game, {rk(u['off_rank'])}).",
                                f"They don't hit enough; only {N._num(len(clubs) - u['off_rank'])} clubs score fewer runs."
                                if len(clubs) - u['off_rank'] > 1 else "They don't hit enough; only one club scores fewer runs."
                                if len(clubs) - u['off_rank'] == 1 else "They don't hit enough; nobody scores fewer runs.",
                                f"Runs are hard to come by: {u['rpg']:.1f} a game, {rk(u['off_rank'])}.",
                                f"The bats have gone quiet: {u['rpg']:.1f} runs a game, {rk(u['off_rank'])}.",
                                f"They need more offense ({u['rpg']:.1f} runs a game, {rk(u['off_rank'])}).",
                                f"Their pitchers don't get much support: {u['rpg']:.1f} runs a game.",
                                f"The lineup ranks {rk(u['off_rank'])} in runs, and it's costing them."))
            elif worst_u[0] == "rot":
                bits.append(say("w_rot", f"The rotation is the concern: {an(u['rot_era'])} {u['rot_era']:.2f} ERA, {rk(u['rot_rank'])} in "
                                         "the majors.",
                                f"Starting pitching holds them back ({u['rot_era']:.2f} ERA, {rk(u['rot_rank'])}).",
                                f"The starters have struggled, with {an(u['rot_era'])} {u['rot_era']:.2f} ERA.",
                                f"Too many early holes: the rotation's {u['rot_era']:.2f} ERA is {rk(u['rot_rank'])}.",
                                f"They need more from the starters ({u['rot_era']:.2f} ERA, {rk(u['rot_rank'])}).",
                                f"The rotation hasn't held up its end, {rk(u['rot_rank'])} in ERA at "
                                f"{u['rot_era']:.2f}.",
                                f"Starting pitching is the issue: {u['rot_era']:.2f} ERA, {rk(u['rot_rank'])}."))
            else:
                bits.append(say("w_pen", f"The bullpen is the weak link: {an(u['pen_era'])} {u['pen_era']:.2f} ERA, "
                                         f"{rk(u['pen_rank'])} in the majors.",
                                f"Late leads aren't safe; the bullpen has {an(u['pen_era'])} {u['pen_era']:.2f} ERA "
                                f"({rk(u['pen_rank'])}).",
                                f"Relief has been a problem ({u['pen_era']:.2f} ERA, {rk(u['pen_rank'])}).",
                                f"The late innings are an adventure: {an(u['pen_era'])} {u['pen_era']:.2f} bullpen ERA, "
                                f"{rk(u['pen_rank'])}.",
                                f"They need bullpen help ({u['pen_era']:.2f} ERA, {rk(u['pen_rank'])}).",
                                f"Too many games have slipped away late; the pen's ERA is {u['pen_era']:.2f}.",
                                f"The relievers rank {rk(u['pen_rank'])} in ERA, and it shows."))
        elif u["hole"] and not (u["hole"][1] is not None and (lambda pn: pn and int(pn.split()[0]) >= 100)(
                x.plus_now(u["hole"][1]))):  # (a hitter doing well by OPS+ or ERA+ isn't the weak spot, whatever
            # his ratings say)
            role_, k_ = u["hole"]
            ln = x.short_line(k_) if k_ is not None else ""
            pn = x.plus_now(k_) if k_ is not None else ""
            has_ = (f"has {an(int(pn.split()[0]))} {pn} ({ln})" if pn and ln and pn.split()[0].isdigit() else
                    f"is at {ln}" if ln else "")  # (number first: "has an 88 OPS+ (.262, 4 HR, 20 RBI)")
            ln = f"{pn}, {ln}" if pn and ln else ln
            spot_ = NEED_WORDS.get(role_, role_)
            at_ = ("in " if "field" in spot_ and "infield" not in spot_ else "at ") + spot_  # ("in right field")
            bits.append(say("hole", f"{cap(spot_)} has been a soft spot" + (f": {x.name(k_)} {has_}." if has_ else "."),
                            f"The weak spot is {spot_}" + (f", where {x.name(k_)} {has_}." if has_ else "."),
                            f"They could use help {at_}" + (f" ({x.name(k_)}: {ln})." if ln else "."),
                            f"{cap(spot_)} is the spot to upgrade" + (f"; {x.name(k_)} {has_}." if has_ else "."),
                            f"If they make a move, look at {spot_}" + (f" ({x.name(k_)}: {ln})." if ln else "."),
                            f"The lineup's weak link is {at_}" + (f", where {x.name(k_)} {has_}." if has_ else "."),
                            f"{cap(spot_)} hasn't produced" + (f" ({x.name(k_)}: {ln})." if ln else ".")))
        # 4. one more thing, if there's room: luck, a streak, a key player hurt, what's next
        gpn = v["w"] + v["l"]
        exp = round(v["pyth"] * gpn)
        extra = []
        if v["w"] - exp >= 3:
            extra.append(say("lucky", f"The record is {N._num(v['w'] - exp)} wins better than the run differential "
                                      "says; some regression may be coming.",
                             f"They've won more close games than you'd expect, and the run differential ({dtxt}) "
                             "says it may not last.",
                             f"The run differential ({dtxt}) points to about {exp} wins, not {v['w']}.",
                             f"Some of this is luck: they've won {N._num(v['w'] - exp)} more than their runs say they "
                             "should have.",
                             f"Their {dtxt} run differential doesn't match the record; expect that to even out.",
                             f"Expect some regression: the {dtxt} run differential says {exp} wins, not {v['w']}."))
        elif exp - v["w"] >= 3:
            extra.append(say("unlucky", f"The run differential ({dtxt}) says they should have about {exp} wins; better "
                                        "days may be ahead.",
                             f"They've been unlucky in close games: {N._num(exp - v['w'])} fewer wins than the runs "
                             "say.",
                             f"They're better than the record: the run differential ({dtxt}) says about {exp} wins.",
                             f"The close games haven't gone their way; the runs say {exp} wins, not {v['w']}.",
                             f"Better luck should come; their {dtxt} run differential deserves more wins.",
                             f"The record undersells them; a {dtxt} run differential says {exp} wins."))
        run = 0
        for won in reversed(v["form"]):
            if won == v["form"][-1]:
                run += 1
            else:
                break
        if run >= 5:
            extra.append(say("streak" + str(v["form"][-1]), f"They've won {N._num(run)} straight." if v["form"][-1] else
                             f"They've lost {N._num(run)} in a row.", f"The {'winning' if v['form'][-1] else 'losing'} "
                                                                       f"streak is at {N._num(run)}.",
                             f"{N._num(run).capitalize()} straight wins and counting." if v["form"][-1] else
                             f"{N._num(run).capitalize()} straight losses and counting.",
                             f"They haven't lost in {N._num(run)} games." if v["form"][-1] else
                             f"They haven't won in {N._num(run)} games.",
                             f"Make it {N._num(run)} wins in a row." if v["form"][-1] else f"Make it {N._num(run)} losses in a row.",
                             f"They're on {an(N._num(run))} {N._num(run)}-game winning streak." if v["form"][-1] else
                             f"They're on {an(N._num(run))} {N._num(run)}-game losing streak."))
        key = max((k for k in hurt if (on.get(k) or (x.db.team_at(placed[k]) if k in placed else None)) == t
                   and x.value(k) >= 0.6), key=x.value, default=None) if hurt else None
        if key is not None:
            wks = max(1, round(hurt[key] / 7))
            extra.append(say("hurt", f"{x.name(key)} is out for about {N._num(wks)} week{'s' if wks != 1 else ''}.",
                             f"They'll be without {x.name(key)} for roughly {N._num(wks)} week{'s' if wks != 1 else ''}.",
                             f"Losing {x.name(key)} (about {N._num(wks)} week{'s' if wks != 1 else ''}) won't help.",
                             f"{x.name(key)}'s injury, about {N._num(wks)} week{'s' if wks != 1 else ''}, is a blow.",
                             f"{x.name(key)} is sidelined for about {N._num(wks)} week{'s' if wks != 1 else ''}.",
                             f"The injury to {x.name(key)}, out about {N._num(wks)} week{'s' if wks != 1 else ''}, hurts."))
        mine = [g for g in games if t in (g["home"], g["away"])]
        hw = sum(1 for g in mine if g["home"] == t and g["hr"] > g["ar"])
        hl_ = sum(1 for g in mine if g["home"] == t and g["hr"] < g["ar"])
        aw, al_ = v["w"] - hw, v["l"] - hl_
        if not extra and hw + hl_ >= 10 and aw + al_ >= 10 and abs(hw / (hw + hl_) - aw / (aw + al_)) >= 0.25:
            better_home = hw / (hw + hl_) > aw / (aw + al_)
            extra.append(say("split", f"They're {hw}-{hl_} at home and {aw}-{al_} on the road.",
                             (f"Home has been good to them ({hw}-{hl_}); the road ({aw}-{al_}), not so much."
                              if better_home else
                              f"Oddly, they're better away ({aw}-{al_}) than at home ({hw}-{hl_})."),
                             (f"{cap(an(aw))} {aw}-{al_} road record is holding them back." if better_home else
                              f"{cap(an(hw))} {hw}-{hl_} home record is holding them back."),
                             f"Home: {hw}-{hl_}. Road: {aw}-{al_}.",
                             (f"They're a different club at home ({hw}-{hl_}) than on the road ({aw}-{al_})."
                              if better_home else
                              f"They've been better on the road ({aw}-{al_}) than at home ({hw}-{hl_})."),
                             (f"If they could win on the road ({aw}-{al_}) like they do at home ({hw}-{hl_}), they'd be higher."
                              if better_home else
                              f"If they could win at home ({hw}-{hl_}) like they do on the road ({aw}-{al_}), they'd be higher.")))
        one = [g for g in mine if abs(g["hr"] - g["ar"]) == 1]
        ow = sum(1 for g in one if (g["hr"] > g["ar"]) == (g["home"] == t))
        if not extra and len(one) >= 8 and (ow >= 0.7 * len(one) or ow <= 0.3 * len(one)):
            extra.append(say("onerun", f"They're {ow}-{len(one) - ow} in one-run games.",
                             f"One-run games have gone {'their' if ow * 2 > len(one) else 'against them'}: "
                             f"{ow}-{len(one) - ow}.",
                             (f"They keep winning the close ones ({ow}-{len(one) - ow} in one-run games)."
                              if ow * 2 > len(one) else
                              f"They can't win a close one: {ow}-{len(one) - ow} in one-run games."),
                             f"In one-run games: {ow}-{len(one) - ow}.",
                             (f"Close games are a strength: {ow}-{len(one) - ow} in one-run games."
                              if ow * 2 > len(one) else
                              f"Close games are a weakness: {ow}-{len(one) - ow} in one-run games."),
                             (f"They've been clutch in tight ones, {ow}-{len(one) - ow} when the margin is a run."
                              if ow * 2 > len(one) else
                              f"The tight ones keep getting away: {ow}-{len(one) - ow} when the margin is a run.")))
        # (a big run differential, either way)
        if not extra and gpn >= 15 and abs(diff) >= 2 * gpn ** 0.5 * 3:
            best_d = max(clubs, key=lambda o: now[o]["rs"] - now[o]["ra"])
            worst_d = min(clubs, key=lambda o: now[o]["rs"] - now[o]["ra"])
            if t == best_d and any(dtxt in z for z in bits):
                pass  # (said already)
            elif t == best_d:
                extra.append(say("dbest", f"Their {dtxt} run differential is the best in baseball.",
                                 f"No one has outscored opponents by more ({dtxt}).",
                                 f"At {dtxt}, the run differential backs up the record.",
                                 f"Nobody has a better run differential than their {dtxt}.",
                                 f"The {dtxt} run differential leads the majors.",
                                 f"They've outscored opponents by {dtxt.lstrip('+')} runs, tops in baseball."))
            elif t == worst_d:
                extra.append(say("dworst", f"Their {dtxt} run differential is the worst in baseball.",
                                 f"No one has been outscored by more ({dtxt}).",
                                 f"A {dtxt} run differential says this isn't a fluke.",
                                 f"Nobody has a worse run differential than their {dtxt}.",
                                 f"The {dtxt} run differential is last in the majors.",
                                 f"They've been outscored by {dtxt.lstrip('-')} runs, the most in baseball."))
        # (what's next: a long homestand or road trip, or a big series with a club near them)
        ng = next_game(x, t, today)
        if not extra and ng and not ng["played"]:
            opp = ng["away"] if ng["home"] == t else ng["home"]
            home = ng["home"] == t
            if opp in now and abs(now[opp]["rank"] - r) <= 3:
                extra.append(say("next", f"Next up: the {x.club(opp)} (No. {now[opp]['rank']}), "
                                         f"{'at home' if home else 'on the road'}.",
                                 (f"A good test is next: {'the ' + x.club(opp) + ' come to town' if home else 'a trip to face the ' + x.club(opp)}"
                                  f", ranked No. {now[opp]['rank']}.") if now[opp]["rank"] < r else
                                 f"A winnable series is next, {'home' if home else 'on the road'} against the "
                                 f"No. {now[opp]['rank']} {x.club(opp)}.",
                                 f"They see the {x.club(opp)}, No. {now[opp]['rank']}, next.",
                                 f"Coming up: the No. {now[opp]['rank']} {x.club(opp)}, {'at home' if home else 'on the road'}.",
                                 f"The {x.club(opp)} (No. {now[opp]['rank']}) are next, {'at home' if home else 'away'}.",
                                 f"On deck: {'a home series with' if home else 'a road trip to face'} the {x.club(opp)}, No. {now[opp]['rank']}."))
        od = (c.get("odds") or {}).get(t)
        if od and gpn >= 0.5 * total and 8 <= od[1] <= 92 and len(extra) < 2:  # (a race still open: its chances)
            extra.append(say("odds", f"Their postseason chances: about {od[1]:.0f}%.",
                             f"The simulations give them {an(round(od[1]))} {od[1]:.0f}% shot at October.",
                             f"Play the rest of the season out a few hundred times and they make it {od[1]:.0f}% of the "
                             "time.",
                             f"Their odds of making the postseason: {od[1]:.0f}%.",
                             f"The simulations put their playoff chances at {od[1]:.0f}%.",
                             f"Postseason odds: {od[1]:.0f}%."))
        if ng and not ng["played"] and extra and extra[-1].startswith(("Next up", "A good test", "A winnable", "They see")):
            pp = probs.get(N.game_key(ng), {})
            if t in pp:
                extra[-1] = extra[-1][:-1] + f", with {x.name(pp[t])} lined up for the opener."
        if wk_lines.get(t) and len(extra) < 2 and wk_who.get(t) not in (u["hitter"], u["starter"]):  # (the week's best)
            extra.insert(0 if not extra else 1, say("wk", *wk_lines[t]))
        if extra:
            bits.append(extra[0])
        move = ("" if not prev or f"No. {prev}" in " ".join(bits) else f"Last week: {prev}. ")
        items.append((f"{r}. {x.full(t)} ({rec})", move + " ".join(bits)))
    climb = max(clubs, key=lambda t: (week_ago[t]["rank"] - now[t]["rank"]) if week_ago else 0)
    fall = min(clubs, key=lambda t: (week_ago[t]["rank"] - now[t]["rank"]) if week_ago else 0)
    top = ranked[0]
    lead = [pick(seedw, f"The {x.club(top)} are No. 1" + (" again." if week_ago and week_ago[top]["rank"] == 1 else
                                                          ", taking over the top spot."),
                 f"It's the {x.club(top)} at the top" + (", same as last week." if week_ago and week_ago[top]["rank"] == 1
                                                          else ", a new No. 1."),
                 f"The {x.club(top)} lead this week's rankings.",
                 f"No change at the top: the {x.club(top)} are still No. 1." if week_ago and week_ago[top]["rank"] == 1
                 else f"There's a new No. 1: the {x.club(top)}.",
                 f"The {x.club(top)} hold the top spot" + (" for another week." if week_ago and
                                                           week_ago[top]["rank"] == 1 else "."),
                 f"First place in the rankings goes to the {x.club(top)}.")]
    if week_ago:
        up = week_ago[climb]["rank"] - now[climb]["rank"]
        dn = now[fall]["rank"] - week_ago[fall]["rank"]
        if up >= 3:
            lead.append(pick(seedw + "c", f"The biggest climb belongs to the {x.club(climb)}, up {N._num(up)}.",
                             f"The {x.club(climb)} made the biggest jump, {N._num(up)} spots.",
                             f"No one rose further than the {x.club(climb)} ({N._num(up)} spots).",
                             f"The {x.club(climb)} are the week's big movers, up {N._num(up)}.",
                             f"Up {N._num(up)} spots, the {x.club(climb)} made the week's biggest move.",
                             f"The {x.club(climb)} jumped {N._num(up)} spots, the most of anyone."))
        if dn >= 3:
            lead.append(pick(seedw + "f", f"The {x.club(fall)} took the biggest fall, down {N._num(dn)}.",
                             f"The {x.club(fall)} dropped the most, {N._num(dn)} spots.",
                             f"Nobody fell further than the {x.club(fall)}, down {N._num(dn)}.",
                             f"It was a rough week for the {x.club(fall)}, who slid {N._num(dn)} spots.",
                             f"Down {N._num(dn)} spots, the {x.club(fall)} had the week's biggest drop.",
                             f"The {x.club(fall)} tumbled {N._num(dn)} spots, the most of anyone."))
    user = c.get("user")
    if user in now and user != top and week_ago and user == fall and dn >= 3:
        lead.append(f"They're No. {now[user]['rank']}.")
    elif user in now and user != top:
        ur = now[user]["rank"]
        lead.append(pick(seedw + "u", f"The {x.club(user)} are No. {ur}.",
                         f"The {x.club(user)} come in at No. {ur}.",
                         f"Look for the {x.club(user)} at No. {ur}.",
                         f"The {x.club(user)} check in at No. {ur}" +
                         (f", {'up' if week_ago[user]['rank'] > ur else 'down'} from {week_ago[user]['rank']}."
                          if week_ago and week_ago[user]["rank"] != ur else "."),
                         f"The {x.club(user)} sit at No. {ur}.", f"No. {ur}: the {x.club(user)}."))
    blocks = [("p", " ".join(lead))]
    chem = clubhouse_line(x, seedw, user)
    if chem:
        blocks.append(("p", chem))
    blocks += [("note", "Ranked by record, run differential and the last ten games."), ("ol", items)]
    head = pick(seedw + "h", f"Power Rankings: the {x.club(top)} are No. 1",
                f"Power Rankings: {x.club(top)} on top" + (f", {x.club(climb)} on the rise" if week_ago and
                                                          week_ago[climb]["rank"] - now[climb]["rank"] >= 3 else ""),
                f"Power Rankings, week of {N.day(today).strftime('%B')} {N.day(today).day}",
                "Power Rankings: who's hot and who's not",
                f"Power Rankings: the {x.club(top)} lead the way" + (
                    f"; the {x.club(fall)} tumble" if week_ago and now[fall]["rank"] - week_ago[fall]["rank"] >= 5
                    else ""),
                f"Power Rankings: the {x.club(top)} set the pace",
                f"Power Rankings: nobody's catching the {x.club(top)}" if week_ago and week_ago[top]["rank"] == 1
                else f"Power Rankings: {x.club(top)} take the top spot",
                f"Power Rankings: {x.club(top)} still the team to beat" if week_ago and week_ago[top]["rank"] == 1
                else f"Power Rankings: {x.club(top)} take over the top spot")
    return [(("Power rankings", head, "Every club, first to worst.", today, ranked, [], blocks), head,
             f"The {x.club(top)} are No. 1.", N.WEIGHTS["trade"] * 1.3)]
