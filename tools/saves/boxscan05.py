"""Find the game's per-player season stats (and a box score) in a memory capture (memdump05.py), from the save
captured with it: the save's history rows say exactly what each player's numbers are, so the memory is searched for
them.

    python boxscan05.py <capture.zip> [<later capture.zip>]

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


def main():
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
