"""Find the game's per-player season stats (and a box score) in a memory capture (memdump05.py), from the save
captured with it: the save's history rows say exactly what each player's numbers are, so the memory is searched for
them.

    python boxscan05.py <capture.zip> [<later capture.zip>]
    python boxscan05.py --box <capture.zip>      (the box score in a capture from the box score screen)

1. Where the player keys (u32) sit: the densest runs of them at a fixed stride (roster or player tables).
2. The batting fields' layout: for every batter with 40 at-bats or more, his AB written as a u8 / u16 is found, and
   the distance to his H, HR, RBI, R, BB, SO, G is tallied; distances most players agree on are the record's layout.
   The same for pitchers (outs, ER, SO, BB, W, L, G).
3. With a second capture (a day later, saved): the positions whose values changed by exactly the change in the save.
"""
import collections
import os
import io
import json
import struct
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import news05 as N  # noqa: E402

BAT = ("ab", "h", "hr", "rbi", "r", "bb", "so", "g", "tb", "sb")
PIT = ("outs", "er", "so", "bb", "w", "l", "g", "sv")


def load(path):
    z = zipfile.ZipFile(path)
    info = json.loads(z.read("info.json"))
    regions = [(r["base"], z.read(f"region_{r['base']:x}.bin")) for r in info["regions"]]
    save_name = next(n for n in z.namelist() if n.endswith("data.dat"))
    save = N.read_save(z.read(save_name))
    return info, regions, save


def season(save):
    rows = [r for rs in save["history"].values() for r in rs]
    year = max(r["year"] for r in rows)
    bat, pit = {}, {}
    for k, rs in save["history"].items():
        for r in rs:
            if r["year"] == year:
                (bat if r["batter"] else pit).setdefault(k, collections.Counter()).update(r["stats"])
    return year, bat, pit


def positions(mem, value, width):
    pat = value.to_bytes(width, "little")
    out, i = [], mem.find(pat)
    while i >= 0 and len(out) < 4000:
        if width == 1 or i % width == 0:
            out.append(i)
        i = mem.find(pat, i + 1)
    return out


def key_tables(mem, keys, most=8):
    """runs of player keys at one stride: (start, stride, count)"""
    hits = sorted(i for k in keys for i in positions(mem, k, 4))
    found = []
    for stride in (4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52, 56, 60, 64, 72, 80, 96, 112, 128, 144, 160, 192, 256):
        s = set(hits)
        seen = set()
        for i in hits:
            if i in seen:
                continue
            n, j = 0, i
            while j in s:
                seen.add(j)
                n += 1
                j += stride
            if n >= 20:
                found.append((n, i, stride))
    found.sort(reverse=True)
    return found[:most]


def layout(mem, players, fields, anchor, widths=(1, 2), span=96, least=40):
    """{width: [(field, distance from the anchor field, players agreeing)]}"""
    out = {}
    pool = [(k, s) for k, s in players.items() if s.get(anchor, 0) >= least]
    for w in widths:
        tally = collections.defaultdict(collections.Counter)
        tried = 0
        for k, s in sorted(pool, key=lambda z: -z[1][anchor])[:300]:
            if s[anchor] > (255 if w == 1 else 65535):
                continue
            ps = positions(mem, s[anchor], w)
            if not ps or len(ps) > 400:
                continue
            tried += 1
            mine = collections.defaultdict(set)  # (each player counts once a distance)
            for p in ps:
                lo = max(0, p - span)
                win = mem[lo:p + span + w]
                for f in fields:
                    if f == anchor or s.get(f) is None or s[f] < 2 or s[f] > (255 if w == 1 else 65535):
                        continue
                    pat = int(s[f]).to_bytes(w, "little")
                    j = win.find(pat)
                    while j >= 0:
                        d = lo + j - p
                        if d % w == 0:
                            mine[f].add(d)
                        j = win.find(pat, j + 1)
            for f, ds in mine.items():
                for d in ds:
                    tally[f][d] += 1
        best = []
        for f, c in tally.items():
            d, n = c.most_common(1)[0]
            best.append((f, d, n, tried))
        out[w] = sorted(best, key=lambda z: -z[2])
    return out


def refine(mem, players, fields, anchor, lay, span=96):
    """With a 16-bit layout found: each player's record (where his anchor sits with the agreed fields around it), and
    the byte fields' distances from there (the wins, losses, saves a byte each, say)"""
    agreed = [(f, d) for f, d, n, t in lay.get(2, []) if t and n >= 0.5 * t]
    if len(agreed) < 2:
        return [], []
    recs = []
    for k, st in players.items():
        a = st.get(anchor, 0)
        if not 20 <= a <= 65535:
            continue
        for p in positions(mem, a, 2):
            if sum(1 for f, d in agreed if mem[p + d:p + d + 2] == int(st.get(f, 0)).to_bytes(2, "little")) >= \
                    max(2, len(agreed) - 1):
                recs.append((k, p))
                break
    tally = collections.defaultdict(collections.Counter)
    for k, p in recs:
        st = players[k]
        for f in fields:
            v = st.get(f, 0)
            if f == anchor or any(f == g for g, _ in agreed) or not 2 <= v <= 255:
                continue
            for d in range(-span, span + 1):
                if mem[p + d] == v:
                    tally[f][d] += 1
    byte = []
    for f, c in tally.items():
        d, n = c.most_common(1)[0]
        tries = sum(1 for k, _ in recs if 2 <= players[k].get(f, 0) <= 255)
        if n >= 0.6 * tries:
            byte.append((f, d, n, tries))
    return recs, byte


# ---- the PC version's layout (tywiggins's BoxScoreExtractor v2.1, 2007, read from its code; the Xbox build is the
# same game and compiler, so the same records are likely, at other addresses): the box score hangs off the heap
# block named "attrib.dat" (EA's "EAGL64" allocator), its data 60 bytes after the name; the game's state is 0x231420
# into that block. From there: each side's line score (a byte an inning: away +0x15A44, home +0x16890), runs, hits
# and errors (+0x15AC5/6, +0x16911/2), the lineups (a count at +0x15C74 / +0x16AC0, then u32 keys), and each side's
# 25 batters' box lines (12 bytes each: away +0x176D0, home +0x19B00), bit fields of 8, 9, 2, 6, 6 | 8, 8, 7, 7 |
# 6, 6, 6, 6 bits (BAT_BITS); the at-bat history is 28-byte records (result codes in AB_RESULTS).
PC_STATE = 0x231420
PC_LINE = (0x15A44, 0x16890)
PC_BATTERS = (0x176D0, 0x19B00)
BAT_BITS = ((0, 8), (8, 9), (17, 2), (19, 6), (25, 6), (32, 8), (40, 8), (48, 7), (55, 7), (64, 6), (70, 6), (76, 6),
            (82, 6))
AB_RESULTS = {0: "did not complete", 1: "reached on an error", 2: "fouled out", 3: "flied out", 4: "grounded out",
              5: "fielder's choice", 6: "double play", 8: "single", 9: "double", 10: "triple", 11: "home run",
              12: "walk", 13: "intentional walk", 14: "hit by pitch", 15: "strikeout", 16: "sacrifice"}


def batter_fields(rec):
    """a 12-byte box line's 13 fields (BAT_BITS), meanings to match against the game's box score screen"""
    v = int.from_bytes(rec, "little")
    return [(v >> at) & ((1 << n) - 1) for at, n in BAT_BITS]


def pc_layout(mem, games=()):
    """Where the PC layout's anchors are in a region (the "EAGL64" header, the "attrib.dat" block), and what the PC
    offsets hold from there: each side's line score (checked against the save's games: a match is the layout), and
    the first batters' fields. [lines]"""
    out = []
    for tag in (b"EAGL64", b"attrib.dat"):
        i, hits = mem.find(tag), []
        while i >= 0 and len(hits) < 8:
            hits.append(i)
            i = mem.find(tag, i + 1)
        out.append(f"  {tag.decode()}: " + (", ".join(f"+{h:#x}" for h in hits) or "not found"))
    lines = {tuple(g["aline"]): g for g in games if g.get("played")} | {tuple(g["hline"]): g for g in games
                                                                        if g.get("played")}
    i = mem.find(b"attrib.dat")
    while i >= 0:
        st = i + 60 + PC_STATE
        if st + PC_BATTERS[1] + 25 * 12 <= len(mem):
            for side, off in zip(("away", "home"), PC_LINE):
                inn = list(mem[st + off:st + off + 9])
                hit = lines.get(tuple(inn))
                out.append(f"  from +{i:#x}: {side} line {inn}" + (" (a game in the save: the layout fits)" if hit else ""))
            for side, off in zip(("away", "home"), PC_BATTERS):
                recs = [batter_fields(mem[st + off + 12 * j:st + off + 12 * j + 12]) for j in range(3)]
                out.append(f"  {side} batters 1-3: {recs}")
        i = mem.find(b"attrib.dat", i + 1)
    return out


# The Xbox build's box score (found in a real capture on the game's box score screen, FORMAT_NOTES 3.12): two
# team blocks 0xE4C apart in the 64 MB RAM (the home club's first), each: the line score a byte an inning (+0), the
# pitchers in the order they pitched (+0x84, 8 bytes: key, then 4), the batting order (+0x104, 9 x 12 bytes: key,
# 4, the position 1 C ... 9 DH), the roster (+0x234, 25 x 0x34: key first), then "IG Stat DB" objects (+0x74C on),
# each pointing (at +32 from its name; an Xbox address, 0x80000000 + the RAM offset) to a stat for the 25 roster
# players in roster order: 12 or 4 bytes each, bit fields. The first seven are the game:
XB_TEAM_GAP = 0xE4C
XB_PITCHERS, XB_ORDER, XB_ROSTER, XB_STATS = 0x84, 0x104, 0x234, 0x74C
XB_PIT = {"g": (0, 8), "ip": (8, 8), "thirds": (17, 2), "w": (19, 6), "l": (25, 6), "r": (32, 8), "er": (40, 8),
          "sv": (48, 7), "gs": (64, 6), "cg": (70, 6)}  # stat 0 (the saves: checked against the save's)
XB_GAME = {"g": (0, 8), "sb": (8, 8), "cs": (16, 7), "r": (23, 8)}  # stat 1 (4 bytes)
XB_FIELD = {"po": (0, 11), "e": (11, 6), "a": (17, 15)}  # stat 2 (4 bytes): fielding; the errors add up to the
# line score's (3 games), the putouts to about the outs (a few over: not checked), the assists not checked
XB_PIT_SPLIT = {"bb": (0, 7), "so": (14, 7), "bb2": (23, 7), "1b": (32, 8), "2b": (40, 8), "3b": (48, 4), "hr": (52, 7),
                "bf": (69, 11)}  # stats 3 and 4: a pitcher's line against each side (added together); each adds up to
# the other club's hitters' (bb2 their bb2), 4 games
XB_BAT_SPLIT = {"hr": (0, 7), "rbi": (7, 8), "1b": (15, 8), "2b": (23, 8), "3b": (32, 7), "so": (39, 8),
                "bb": (47, 8), "x55": (55, 8), "sf": (64, 7), "x71": (71, 7), "bb2": (78, 7), "pa": (85, 11)}
# stats 5 and 6: a batter's line against each hand of pitcher (added together); bb2 another walk the save counts as
# one (intentional, or hit by pitch); sf the sacrifice flies; x55 part of the at-bats (reached on an error, it seems:
# never more than the other club's errors), x71 not seen yet (sacrifice bunts?): out of the at-bats. Checked against
# a whole season (the second set of seven stats is the season so far, refreshed for a game you play): every hitter's
# hits, total bases, at-bats, walks, sacrifice flies, runs, steals; every pitcher's wins, losses, outs, earned runs,
# games, saves. (The third set and the two "IG Career DB" ones are other seasons and careers: the saves have those.)
# The pitchers' entries (+0x84) after the key: the inning he came in (0 the first), the inning he left (0 when he
# finished), and his club's lead when he left (signed; the next pitcher's lead coming in), a byte each


def _bits(v, f):
    at, n = f
    return (v >> at) & ((1 << n) - 1)


def xbox_blocks(mem):
    """the two team blocks' offsets in a 64 MB RAM region, found by their stat objects: a block's first "IG Stat DB"
    sits XB_STATS in, and the other's XB_TEAM_GAP on; [] when there's no box score (only on its screen)"""
    out, i = [], mem.find(b"IG Stat DB\x00")
    while i >= 0:
        t = i - XB_STATS
        if t >= 0 and mem[t + XB_TEAM_GAP + XB_STATS:t + XB_TEAM_GAP + XB_STATS + 11] == b"IG Stat DB\x00":
            keys = [struct.unpack_from("<I", mem, t + XB_ROSTER + 0x34 * j)[0] for j in range(25)]
            keys2 = [struct.unpack_from("<I", mem, t + XB_TEAM_GAP + XB_ROSTER + 0x34 * j)[0] for j in range(25)]
            if sum(1 for k in keys + keys2 if k) >= 40:
                return [t, t + XB_TEAM_GAP]
        i = mem.find(b"IG Stat DB\x00", i + 1)
    return out


def xbox_box(mem):
    """the box score on the game's box score screen (or of the game being played), as League News reads it
    (news05.read_boxes): {"bat": [side: [[player, AB, R, H, RBI, HR, BB, SO]]], "pit": [side: [[player, outs, H, R,
    ER, BB, SO, decision]]], "order": [side: [(player, position)]], "line": [side: runs by inning], "roster": [side:
    the 25 keys]}, the home club first (the caller names the clubs, by the roster); None without one"""
    blocks = xbox_blocks(mem)
    if not blocks:
        return None
    return xbox_box_at(lambda off, n: mem[off:off + n], blocks[0])


def xbox_box_at(read, t):
    """xbox_box from the home club's block at RAM offset t, reading RAM with read(offset, length) -> bytes (the
    whole RAM in a capture; the running game's, a piece at a time, in boxwatch05)"""
    u32 = lambda off: struct.unpack("<I", read(off, 4))[0]
    out = dict(bat=[], pit=[], order=[], line=[], roster=[], err=[])
    for t in (t, t + XB_TEAM_GAP):
        team = read(t, XB_STATS + 0x400)
        if team[XB_STATS:XB_STATS + 11] != b"IG Stat DB\x00":
            return None
        roster = [struct.unpack_from("<I", team, XB_ROSTER + 0x34 * j)[0] for j in range(25)]
        stats, i = [], XB_STATS
        while len(stats) < 7:
            i = team.find(b"IG Stat DB\x00", i)
            if i < 0:
                return None
            ptr = struct.unpack_from("<I", team, i + 32)[0] - 0x80000000
            size = u32(ptr - 12) // 25  # (the heap block's size: 25 records)
            if size not in (4, 12, 16):
                return None
            data = read(ptr, size * 25)
            stats.append([int.from_bytes(data[size * j:size * (j + 1)], "little") for j in range(25)])
            i += 1
        order = []
        for j in range(9):
            k = struct.unpack_from("<I", team, XB_ORDER + 12 * j)[0]
            if k:
                order.append((k, team[XB_ORDER + 12 * j + 8]))
        pitched, pen = [], []
        for j in range(16):
            k = struct.unpack_from("<I", team, XB_PITCHERS + 8 * j)[0]
            if not k:
                break
            pitched.append(k)
            came, left, lead = struct.unpack_from("<BBb", team, XB_PITCHERS + 8 * j + 4)
            pen.append([k, came, left, lead])
        line = list(team[0:30])
        while len(line) > 9 and not line[-1]:
            line.pop()
        bat, pit = {}, {}
        for j, k in enumerate(roster):
            if not k or not _bits(stats[1][j], XB_GAME["g"]):
                continue
            b = {f: _bits(stats[5][j], at) + _bits(stats[6][j], at) for f, at in XB_BAT_SPLIT.items()}
            if b["pa"]:
                h = b["1b"] + b["2b"] + b["3b"] + b["hr"]
                walks = b["bb"] + b["bb2"]
                ab = b["pa"] - walks - b["x55"] - b["sf"] - b["x71"]
                bat[k] = [k, ab, _bits(stats[1][j], XB_GAME["r"]), h, b["rbi"], b["hr"], walks, b["so"],
                          b["2b"], b["3b"], _bits(stats[1][j], XB_GAME["sb"])]
            p0 = stats[0][j]
            if _bits(p0, XB_PIT["g"]):
                q = {f: _bits(stats[3][j], at) + _bits(stats[4][j], at) for f, at in XB_PIT_SPLIT.items()}
                dec = "W" if _bits(p0, XB_PIT["w"]) else "L" if _bits(p0, XB_PIT["l"]) else \
                    "S" if _bits(p0, XB_PIT["sv"]) else ""
                pit[k] = [k, 3 * _bits(p0, XB_PIT["ip"]) + _bits(p0, XB_PIT["thirds"]),
                          q["1b"] + q["2b"] + q["3b"] + q["hr"], _bits(p0, XB_PIT["r"]), _bits(p0, XB_PIT["er"]),
                          q["bb"] + q["bb2"], q["so"], dec]
        first = [k for k, _ in order if k in bat]
        out["bat"].append([bat[k] for k in first] + [r for k, r in bat.items() if k not in first])
        out["pit"].append([pit[k] for k in pitched if k in pit] + [r for k, r in pit.items() if k not in pitched])
        out["err"].append([[k, _bits(stats[2][j], XB_FIELD["e"])] for j, k in enumerate(roster)
                           if k and _bits(stats[2][j], XB_FIELD["e"])])
        out["order"].append(order)
        out.setdefault("pen", []).append(pen)
        out["line"].append(line)
        out["roster"].append(roster)
    return out


def main():
    if sys.argv[1:2] == ["--box"]:  # the box score in a capture made on the box score screen
        info, regions, save = load(sys.argv[2])
        ram = max((d for _, d in regions), key=len)
        box = xbox_box(ram)
        if not box:
            print("No box score in this capture (it's there only while the box score screen is up).")
            return
        db_names = save["names"]
        for side, title in ((1, "away"), (0, "home")):
            print(f"\n{title}: line {box['line'][side]}")
            for r in box["bat"][side]:
                print(f"  {db_names.get(r[0]) or hex(r[0]):24} AB {r[1]} R {r[2]} H {r[3]} RBI {r[4]} HR {r[5]} "
                      f"BB {r[6]} SO {r[7]}")
            for r in box["pit"][side]:
                print(f"  {db_names.get(r[0]) or hex(r[0]):24} IP {r[1] // 3}.{r[1] % 3} H {r[2]} R {r[3]} ER {r[4]} "
                      f"BB {r[5]} SO {r[6]} {r[7]}")
        return
    info, regions, save = load(sys.argv[1])
    year, bat, pit = season(save)
    print(f"capture {info['label']} {info['time']}: {len(regions)} regions, "
          f"{sum(len(d) for _, d in regions) >> 20} MB; save of {N.day(max(g['day'] for g in save['games'] if g['played'])) if any(g['played'] for g in save['games']) else '?'}")
    print(f"{year}: {len(bat)} batters, {len(pit)} pitchers with lines")
    keys = list(save["names"]) or list(bat) + list(pit)
    for base, mem in regions:
        print(f"\n== region {base:#x} ({len(mem) >> 20} MB)")
        for line in pc_layout(mem, save["games"]):  # (the PC box score extractor's layout first)
            print(line)
        for n, i, stride in key_tables(mem, keys):
            print(f"  {n} player keys from +{i:#x}, every {stride} bytes")
        for title, players, fields, anchor in (("batting", bat, BAT, "ab"), ("pitching", pit, PIT, "outs")):
            lay = layout(mem, players, fields, anchor, least=20)
            for w, best in lay.items():
                good = [(f, d, n, t) for f, d, n, t in best if t and n >= 0.5 * t]
                if good:
                    print(f"  {title}, {8 * w}-bit fields: " + ", ".join(f"{f} {d:+d} ({n}/{t})" for f, d, n, t in good))
            recs, byte = refine(mem, players, fields, anchor, lay)
            if recs:
                ps = sorted(p for _, p in recs)
                gaps = collections.Counter(b - a for a, b in zip(ps, ps[1:]))
                print(f"  {title}: {len(recs)} records found, from +{ps[0]:#x}; most common gap {gaps.most_common(2)}")
            if byte:
                print(f"  {title}, byte fields: " + ", ".join(f"{f} {d:+d} ({n}/{t})" for f, d, n, t in byte))
    if len(sys.argv) > 2:
        info2, regions2, save2 = load(sys.argv[2])
        _, bat2, pit2 = season(save2)
        print(f"\n== changes to {info2['label']} {info2['time']}")
        for (b1, m1), (b2, m2) in zip(regions, regions2):
            if b1 != b2:
                continue
            changed = sum(1 for i in range(0, min(len(m1), len(m2)), 4096) if m1[i:i + 4096] != m2[i:i + 4096])
            print(f"  region {b1:#x}: {changed} pages of 4 KB changed")


if __name__ == "__main__":
    main()
