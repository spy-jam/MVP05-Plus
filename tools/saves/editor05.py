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
  Editor.set_pitching(key, stamina, control, velocity)
                                        a pitcher's stamina and his fastball's control and velocity (0-100)
  Editor.write(root, why)               the changed save signed and written, backed up first (Saves > Backups); the
                                        edits noted in League News' ledger, so it doesn't report them as the game's

Where it is (FORMAT_NOTES.md, "Pitch types and movement"): the 20-byte pitching records after the 1800-entry stats
key list in tagged region 16-17, by that list's row. Pitches 2-5 are 25 bits each from bit 64 (movement 7 bits,
control at +7, velocity at +14), each pitch's type in the four bits at 59, 85, 110 and 135.
"""
import os
import struct

import news05 as N
import saves05 as S

PITCHES = {1: "changeup", 2: "curveball", 3: "knuckleball", 4: "screwball", 5: "sinker", 6: "slider", 7: "splitter",
           8: "two-seam fastball", 9: "cutter", 10: "circle change", 11: "forkball", 12: "knuckle curve",
           13: "palmball", 14: "slurve"}
SLOTS = ((64, 59), (89, 85), (114, 110), (139, 135))  # (each pitch's first bit, its type's)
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
MAX_PAY = 256 * 100_000  # (f18 is 8 bits: $100,000 to $25.6M)
MAX_YEARS = 5  # (f19 has room for 7; the game's own deals run 1-5 years, and no save has shown more than 4 left)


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
        if not C.verify_xbox(self.file):
            raise EditError("that save's signature doesn't check out; it's left as it is")
        self.meta = C.parse_xbox(self.file)
        if self.meta.get("typ") != "Dynasty":
            raise EditError("players can be changed in dynasty saves (not owner mode yet); its Budget and Team Changer tabs "
                            "work in both")
        self.x = bytearray(self.meta["payload"])
        self.save = N.read_save(self.file)
        self.changed = []

    # ---- players --------------------------------------------------------------------------------------------
    def name(self, k):
        return self.save["names"].get(k, f"player {k}")

    def find(self, text):
        t = text.lower().strip()
        return sorted(((k, n) for k, n in self.save["names"].items() if t in n.lower()), key=lambda kn: kn[1])

    # ---- pitches --------------------------------------------------------------------------------------------
    def _bits(self, k):
        at = _pitch_rows(bytes(self.x)).get(k)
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
            out.append(dict(kind=kind, name=PITCHES.get(kind, ""), movement=f(p) & 15, control=f(p + 7),
                            velocity=f(p + 14)) if kind else None)
        return dict(stamina=f(32), current=f(CURRENT), fastball=dict(control=f(45), velocity=f(52)), pitches=out)

    def set_pitch(self, k, slot, kind, movement, control, velocity):
        if not 0 <= slot < 4:
            raise EditError("a pitcher has four pitches besides his fastball (slots 0-3)")
        if kind and kind not in PITCHES:
            raise EditError(f"no pitch type {kind}")
        at, v = self._bits(k)
        p, t = SLOTS[slot]
        v &= ~(15 << t)
        v |= (kind & 15) << t
        for off, val, top in ((0, movement, 15), (7, control, 100), (14, velocity, 100)):
            if not 0 <= val <= top:
                raise EditError(f"{val} is out of range (0-{top})")
            v &= ~(127 << (p + off))
            v |= (val & 127) << (p + off)
        self.x[at:at + 24] = v.to_bytes(24, "little")
        self._note(k, ratings=True)
        self.changed.append(f"{self.name(k)}: pitch {slot + 2} set to {PITCHES.get(kind, 'none')}")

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

    def spare(self, pitcher):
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
        return min(pool, key=lambda k: (self.skill(k, pitcher) > line10, k in sv["history"], self.skill(k, pitcher), k))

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
        o, r = _record(bytes(self.x), _key_rows(x)[b])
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

    # ---- contracts and ratings --------------------------------------------------------------------------------
    def _row(self, k):
        row = _key_rows(bytes(self.x)).get(k)
        if row is None or row >= 3250:
            raise EditError(f"{self.name(k)} isn't in this save's player list")
        return row

    def _note(self, k, **what):
        self.__dict__.setdefault("edits", {}).setdefault(k, {}).update(what)

    def contract(self, k):
        """(pay a year in dollars, years left with this season) or None: no contract"""
        f = _fields(_record(bytes(self.x), self._row(k))[1])
        return ((f["f18"] + 1) * 100_000, f["f19"]) if f["f19"] else None

    def set_contract(self, k, pay, years):
        if k not in self.save["placed"]:
            raise EditError(f"{self.name(k)} isn't on any roster: a free agent signs in the game")
        if not 100_000 <= pay <= MAX_PAY:
            raise EditError(f"the pay goes from $100K to ${MAX_PAY / 1e6:.1f}M a year")
        if not 1 <= years <= MAX_YEARS:
            raise EditError(f"a contract runs 1 to {MAX_YEARS} years")
        o, r = _record(bytes(self.x), self._row(k))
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
        if i is None:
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

    def _table(self, t, row):
        o = _tags(bytes(self.x))[t] + 4 + 16 * row
        return o, struct.unpack_from("<I", self.x, o)[0]

    def ratings(self, k):
        """{name: value} (RATINGS), as the game shows them"""
        row = self._row(k)
        f = _fields(_record(bytes(self.x), row)[1])
        out = {}
        for n, at, top in RATINGS:
            if isinstance(at, int):
                out[n] = (self._table(at, row)[1] >> top) & 127
            else:
                out[n] = f[at] if top == 100 else movement_shown(f[at])
        return out

    def set_ratings(self, k, **values):
        row = self._row(k)
        o, r = _record(bytes(self.x), row)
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
            if not 0 <= val <= 100:
                raise EditError(f"{what}: {val} is out of range (0-100)")
            v = (v & ~(127 << p)) | (val << p)
        self.x[at:at + 24] = v.to_bytes(24, "little")
        self._note(k, ratings=True)
        self.changed.append(f"{self.name(k)}: stamina and fastball set")

    def note_edits(self, root):
        """the edits into League News' ledger ("edits": {key: dict(day, contract [pay, years], ratings day)}), so it
        reads a contract set here as one already running and leaves the ratings changed here out of its scouting
        reports (a ledger with only these in it when League News has none yet)"""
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

    def built(self):
        fixed = self.settle_stamina()
        if fixed:
            self.changed.append("current stamina brought down to the rating: " + ", ".join(fixed))
        C, _ = S._lib()
        out = C.build_xbox(self.file, dict(name=self.meta["name"], typ=self.meta["typ"], flags=self.meta["flags"],
                                           payload=bytes(self.x)))
        if not C.verify_xbox(out):
            raise EditError("the changed save didn't pass its signature check; nothing written")
        return out

    def write(self, root, why="Dynasty Save Editor changes"):
        S._check_not_running()
        out = self.built()
        b = S.backup_folder(root, self.folder, why)
        dat = os.path.join(self.folder, "data.dat")
        with open(dat + ".part", "wb") as f:
            f.write(out)
        os.replace(dat + ".part", dat)
        self.note_edits(root)
        return b


def open_save(folder):
    return Editor(folder)


def earlier_copies(root, folder):
    """[(label, folder)]: the backups of this save, oldest first (save backups/<time>/E/UDATA/45410056/<its folder>:
    the game's own, made each time it starts, and the Launcher's), to bring a retired player back from"""
    import datetime
    sid = os.path.basename(folder.rstrip("/\\"))
    base = os.path.join(root, "save backups")
    out = []
    try:
        stamps = sorted(os.listdir(base))
    except OSError:
        return out
    for st in stamps:
        f = os.path.join(base, st, "E", "UDATA", S.TITLE, sid)
        if os.path.isfile(os.path.join(f, "data.dat")):
            when = datetime.datetime.fromtimestamp(os.path.getmtime(os.path.join(f, "data.dat")))
            out.append((f"{when:%m-%d-%Y %I:%M %p} (backup: {st})", f))
    return out


def movement_shown(v):
    """the record's movement (0-15) as the game shows it: 0-50 by tens, then 55-95 by fives, and 99 at the top (Mike
    Sweeney's fielding and durability set to 15 read 99 on the Edit Player screen)"""
    return 10 * v if v <= 5 else 99 if v == 15 else 50 + 5 * (v - 5)


def movement_kept(shown):
    """the game's 0-100 movement as the record keeps it (the nearest step)"""
    return min(range(16), key=lambda v: abs(movement_shown(v) - shown))
