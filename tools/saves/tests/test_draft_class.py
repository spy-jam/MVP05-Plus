"""The draft class from MVP 06, with made-up players: a roster save built here and read (draft05.py), the class file
and the list of who was used, and the game's half (src/common/draft_class.cpp, compiled here when there's a C++20
compiler: clang++ or g++) matching and fitting it.
python tests/test_draft_class.py"""
import hashlib
import hmac
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import draft05 as D  # noqa: E402

rng = random.Random(6)
TAG = b"\x1b\x3c\x8f\xf5"


def put(b, at, field, v):
    lo, n = field
    i = int.from_bytes(b[at:at + 88], "little")
    i = i & ~(((1 << n) - 1) << lo) | (v << lo)
    b[at:at + 88] = i.to_bytes(88, "little")


def made_save():
    """a roster save with 128 colleges of 25 made-up players, a quarter in each year"""
    p = bytearray(0xF7800)
    at = [0x19000, 0x19010, 0x19020, 0x20000]
    keys = at[3] + 0x5C
    at += [at[3] + 0x40, keys + 12 * D.PLAYERS]
    at += [at[5] + 4 + 84 * D.PLAYERS + 100]
    at += [at[6] + 4 + 16 * D.PLAYERS]
    last = at[7] + 4 + 16 * D.PLAYERS
    at += [last + 16 * i for i in range(7)]
    prow = at[-1] + 100 + 12 * D.PITCHERS + 8
    at += [prow + 4 + 20 * D.PITCHERS]
    for a in at:
        p[a:a + 4] = TAG
    everyone, pitchers = [], []
    for t in range(D.TEAMS):
        o = 0x1FFB + D.TEAM_SIZE * t
        assert o + D.TEAM_SIZE <= at[3], hex(o)
    for t in range(D.TEAMS):
        for i in range(25):
            key = 0x10000 + 100 * t + i
            r = len(everyone)
            everyone.append(key)
            f = dict(height=24, weight=90, position=[0, 0, 0, 10, 10, 10, 10, 10, 1, 1, 2, 9, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 6][i],
                     second=12, year=rng.randrange(4), bats=rng.randrange(3), throws=rng.randrange(2),
                     number=rng.randrange(100), stance=rng.randrange(36), speed=rng.randrange(36, 100), skin=rng.randrange(6))
            for n in ("arm", "accuracy", "bunting", "fielding", "range", "durability", "discipline", "stealing", "running"):
                f[n] = rng.randrange(16)
            a = at[5] + 4 + 84 * r
            for n, v in f.items():
                put(p, a, D._P[n], v)
            name = f"P{key:x}", f"Last{rng.randrange(900)}"
            p[a + 56:a + 68], p[a + 68:a + 84] = name[0].encode().ljust(12, b"\0"), name[1].encode().ljust(16, b"\0")
            for v in (at[6], at[7]):
                b = v + 4 + 16 * r
                for n, w in dict(contact=rng.randrange(36, 100), power=rng.randrange(36, 100), left=30, center=20, right=50).items():
                    put(p, b, D._B[n], w)
            if f["position"] in (0, 10):
                b = prow + 4 + 20 * len(pitchers)
                pitchers.append((key, b))
    for key, b in pitchers:
        for n, w in dict(stamina=rng.randrange(36, 100), pickoff=5, control=rng.randrange(36, 100),
                         velocity=rng.randrange(88, 96), delivery=rng.randrange(27)).items():
            put(p, b, D._T[n], w)
        for n in range(4):
            q = 27 + 25 * n + (n > 0)
            put(p, b, (q, 4), rng.choice([15, 1, 2, 6, 8, 14]) if n else 2)
            for o, w, v in ((5, 4, 7), (12, 7, rng.randrange(36, 100)), (19, 7, rng.randrange(70, 90))):
                put(p, b, (q + o - (n > 0), w), v)
    for base, cap, ks in ((keys, D.PLAYERS, everyone), (prow - 12 * D.PITCHERS, D.PITCHERS, [k for k, _ in pitchers])):
        struct.pack_into("<2I", p, base - 8, cap, len(ks))
        for i, k in enumerate(ks):
            struct.pack_into("<3I", p, base + 12 * i, k, i, i)
    for t in range(D.TEAMS):
        o = 0x1FFB + D.TEAM_SIZE * t
        p[o + 8:o + 56] = f"College {t}".encode().ljust(48, b"\0")
        struct.pack_into("<I", p, o + 0xC0, 30)
        for i in range(25):
            struct.pack_into("<I", p, o + 0xC4 + 8 * i, 0x10000 + 100 * t + i)
    head = bytearray(D.HEAD)
    head[0x14:0x28] = hmac.new(b"\0" * 16, bytes(p), hashlib.sha1).digest()
    return bytes(head + p)


root = tempfile.mkdtemp()
save = os.path.join(root, "six", "hdd", "E", "UDATA", D.TITLE06, "ABC")
os.makedirs(save)
data = made_save()
open(os.path.join(save, "data.dat"), "wb").write(data)
open(os.path.join(save, "SaveMeta.xbx"), "wb").write("Name=My 06 (Rosters)\r\n".encode("utf-16"))
found = D.saves06(os.path.join(root, "six"))
assert [(s["name"], s["kind"]) for s in found] == [("My 06", "Rosters")], found
assert D.saves06(save)[0]["path"] == found[0]["path"]
cls = D.read06(found[0]["path"])
assert 1300 < len(cls) < 1900 and {p["year"] for p in cls} == {2, 3}
assert all(p["position"] in D.POSITIONS for p in cls)  # (the DHs too)
assert cls == sorted(cls, key=lambda p: -p["score"])
try:
    D.players(*D._tables(data[:-1] + b"x")) and D.read06(__file__)
    raise SystemExit("a file that's no save was read")
except D.DraftError:
    pass

DYN = "3243E3843952"
assert D.current(root, DYN) is None
D.set_class(root, DYN, cls, "My\t06")
c = D.current(root, DYN)
assert c["source"] == "My 06" and len(c["players"]) == len(cls) and not c["used"]
with open(os.path.join(root, D.FOLDER, DYN + "-used.txt"), "w") as f:
    q = cls[0]
    f.write(f"winter\tplayer\n2008\t0000ABCD\t{q['id']}\t{q['first']}\t{q['last']}\t{q['college']}\t3\t{q['position']}\n")
assert D.current(root, DYN)["used"] == 1 and D.current(root, DYN)["players"][0]["id"] == cls[1]["id"]
assert D.colleges(root, DYN) == {0xABCD: (q["first"], q["last"], q["college"], 3, 2008)}
D.carry(root, DYN, "NEW000000000")
assert D.current(root, "NEW000000000")["used"] == 1
D.remove(root, DYN)
assert D.current(root, DYN) is None and D.used(root, DYN)

MAIN = r"""
#include <cassert>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include "draft_class.h"
using namespace draftclass;
int main(int, char** a) {
    std::ifstream f(a[1], std::ios::binary);
    std::stringstream s;
    s << f.rdbuf();
    auto cls = Read(s.str());
    assert(cls.size() == size_t(std::stoi(a[2])));
    assert(Read("player\tx\ty\n\nplayer\t1\ta\tb\tc\t1,2\t\t\t\t\t\n").empty());
    std::mt19937 rng(7);
    auto r = [&](int lo, int hi) { return std::uniform_int_distribution<int>(lo, hi)(rng); };
    std::set<std::string> used, taken{cls[1].first + " " + cls[1].last};
    std::map<std::string, int> seen;
    std::vector<Used> all;
    size_t left = 0;
    for (int winter = 2005; winter < 2016; winter++) {
        std::vector<Rookie> rookies(340);
        for (size_t i = 0; i < rookies.size(); i++) {
            auto& k = rookies[i];
            k.key = uint32_t(i + 1);
            k.position = (int[]){0, 10, 1, 2, 3, 4, 5, 6, 7, 8, 9}[r(0, winter == 2005 ? 10 : 9)];
            k.star = r(0, 4), k.age = 18 + r(0, 200) / 100.0;
            for (auto& v : k.ratings) v = r(2, 12);
            k.ratings[kSpeed] = r(5, 60);
            for (auto& v : k.hitting) v = r(10, 40) + 5 * k.star;
            k.looks = {r(1, 10), 900, 1, 2, 3};
            k.looks.face = 900 + k.looks.skin;
            k.pitching = {r(35, 70), 5, r(30, 60), r(83, 95), 1, {}};
            k.pitching.pitches[0] = {2, r(0, 3), r(30, 60), 74, 4};
        }
        auto in = Fit(cls, rookies, used, taken, rng);
        std::set<size_t> places;
        for (auto& d : in) {
            auto& p = cls[d.prospect];
            auto& k = rookies[d.rookie];
            assert(places.insert(d.rookie).second && p.position == k.position);
            assert(++seen[p.id] == 1 && p.first + " " + p.last != *taken.begin());
            assert(d.age == (p.year == 3 ? 22 : 21) && d.looks.face == 900 + d.looks.skin);
            for (auto v : d.ratings) assert(v >= 0 && v <= 100);
            for (size_t i = 0; i < kRatings; i++) assert(i == kSpeed || d.ratings[i] <= 15);
            if (Pitches(p.position)) {
                assert(d.hitting == k.hitting && d.pitching.velocity >= 77 && d.pitching.velocity <= 98);
                for (size_t i = 0; i < 4; i++) {
                    auto &q = d.pitching.pitches[i], &his = p.pitching.pitches[i];
                    assert(q.type == his.type && q.way == his.way && q.control <= 100 && q.movement <= 15);
                    assert(!q.type || q.velocity <= d.pitching.velocity - 2);
                }
            } else {
                for (auto v : d.hitting) assert(v >= 10 && v <= 80);  // (60 at most, and what three springs add)
            }
            used.insert(p.id);
            all.push_back({winter, p.id, p.first, p.last, p.college, k.key, p.year, p.position});
        }
        // the better player has the better place, in his position
        std::map<int, std::pair<size_t, int>> was;
        for (auto& d : in) {
            int pos = rookies[d.rookie].position;
            if (was.count(pos)) assert(d.prospect > was[pos].first && rookies[d.rookie].star <= was[pos].second);
            was[pos] = {d.prospect, rookies[d.rookie].star};
        }
        left = in.size();
        if (winter == 2005) assert(in.size() > 280 && in.size() < 340);  // (the 9s, who don't exist, stay)
    }
    assert(left < 200);  // the class ran out: the rest stay the game's own
    auto back = ReadUsed(WriteUsed(all));
    assert(back.size() == all.size() && back[5].id == all[5].id && back[5].key == all[5].key && back[5].college == all[5].college);
    assert(Grown(30, 0, 100, false) == 30 && Grown(30, 2, 100, false) > 38 && Grown(99.9, 5, 100, false) <= 100);
    std::cout << all.size() << " drafted in 11 winters\n";
}
"""
cxx = shutil.which("clang++") or shutil.which("g++")
if cxx:
    D.set_class(root, DYN, cls, "x")
    src = os.path.join(HERE, "..", "..", "..", "src", "common")
    main = os.path.join(root, "main.cpp")
    open(main, "w").write(MAIN)
    exe = os.path.join(root, "t.exe")
    subprocess.run([cxx, "-std=c++20", "-Wall", "-O1", "-I", src, main, os.path.join(src, "draft_class.cpp"), "-o", exe], check=True)
    subprocess.run([exe, os.path.join(root, D.FOLDER, DYN + ".txt"), str(len(cls))], check=True)
else:
    print("(no C++ compiler here: the game's half wasn't tested)")
shutil.rmtree(root)
print("ok")
