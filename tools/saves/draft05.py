"""Draft class from MVP 06: the juniors and seniors of an MVP 06 NCAA Baseball save, for a dynasty's winters.

  saves06(folder)                [{path, name, kind}] the MVP 06 saves in an MVP06-Plus folder (or a copied save)
  read06(path)                   [player], best first: every junior and senior on a team
  set_class(root, dynasty, players, source)   written to "draft class/<dynasty's save folder>.txt"
  current(root, dynasty)         {source, players, used} or None          remove(root, dynasty)
  colleges(root, dynasty)        {05 player key: (first, last, college, year, winter)} of everyone drafted out of a class

The game does the rest (src/common/draft_class.h): each winter its rookies become these players, best first by
position, their ratings fitted to the rookies' own. A class file is text, a player a line, tabs between:
  player  id  first  last  college
  year,position,second position,bats,throws,number,height over 48,weight over 100,MVP 06 skin tone,batting stance
  bunting,speed,arm,accuracy,fielding,range,durability,discipline,stealing,baserunning
  contact and power vs LHP, contact and power vs RHP      left,center,right vs LHP and vs RHP (each makes 100)
  stamina,pickoff,control,velocity,delivery               type,movement,control,velocity,way x 4 (type 0: none)

The MVP 06 layout is mvp06-plus' tools/saves/editor06.py (its NOTES.md, "Players and teams").
"""
import hashlib
import hmac
import os
import re
import struct

FOLDER = "draft class"
TITLE06 = "4541008d"
HEAD, SIZES = 0x108, {0x212800: "Dynasty", 0xF7800: "Rosters"}
YEARS = {2: "Junior", 3: "Senior"}
POSITIONS = {0: "SP", 1: "C", 2: "1B", 3: "2B", 4: "3B", 5: "SS", 6: "LF", 7: "CF", 8: "RF", 10: "RP"}  # (both games')
PLAYERS, PITCHERS, TEAMS, TEAM_SIZE = 3250, 1800, 128, 727

# (first bit, bits) in his 84-byte record, his 16 bytes against each hand and a pitcher's 20
_P = dict(height=(0, 6), weight=(6, 8), position=(14, 4), second=(18, 5), year=(44, 3), bats=(47, 2), throws=(49, 1),
          number=(50, 7), stance=(77, 6), speed=(83, 7), arm=(90, 4), accuracy=(96, 4), bunting=(100, 4),
          fielding=(104, 4), range=(108, 4), durability=(112, 4), discipline=(116, 4), stealing=(120, 4),
          running=(124, 4), skin=(160, 3))
_B = dict(contact=(0, 7), power=(7, 7), left=(68, 7), center=(75, 7), right=(82, 7))
_T = dict(stamina=(0, 7), pickoff=(7, 4), control=(13, 7), velocity=(20, 7), delivery=(128, 5))
RATINGS = ("bunting", "speed", "arm", "accuracy", "fielding", "range", "durability", "discipline", "stealing", "running")

# MVP 05's stances and deliveries (data/anims/anims.big: the banks SIGB0000 on, SIGP0000 on) nearest MVP 06's own.
# 06's stances are generic, back, upright and wide by neutral, open and closed; 05's first seven a generic, back,
# crouched, upright, open, high-handed and closed one
_STANCE = [0, 4, 6] * 3 + [1] * 9 + [3] * 9 + [2] * 9
# 06's deliveries: overhand, three-quarter, side, ... ; 05's 0-2 three-quarter, 4 knuckleball, 5-7 overhand, 8 side, 9 sub
_DELIVERY = [5, 6, 7, 0, 1, 2, 8, 5, 6, 7, 0, 1, 2, 8, 8, 8, 9, 5, 6, 7, 0, 1, 2, 8, 8, 9, 4]
mod06 = lambda field: False  # whether the game has MVP 06's, from 59 and 66 (the Launcher sets it: windups06.py)
# the way each type usually breaks for a right-hander (editor05.BREAKS; a left-hander's is 8 less it)
_WAY = {1: 4, 2: 4, 3: 4, 4: 3, 5: 4, 6: 6, 7: 4, 8: 3, 9: 7, 10: 3, 11: 4, 12: 4, 13: 4, 14: 6}


class DraftError(Exception):
    pass


def _get(b, at, field):
    lo, n = field
    return int.from_bytes(b[at + lo // 8:at + (lo + n + 7) // 8], "little") >> lo % 8 & (1 << n) - 1


def _text(b, at, n):
    return bytes(b[at:at + n]).split(b"\0")[0].decode("latin-1").strip()


def saves06(folder):
    """The MVP 06 saves in a folder: an MVP06-Plus one, a hard disk's or a save's own. Newest first."""
    tried = [("hdd", "E", "UDATA", TITLE06), ("E", "UDATA", TITLE06), ("UDATA", TITLE06), (TITLE06,), (),
             ("save library",)]
    out, seen = [], set()
    for sub in tried:
        base = os.path.join(folder, *sub)
        try:
            dirs = [base] + [os.path.join(base, d) for d in sorted(os.listdir(base))]
        except OSError:
            continue
        for d in dirs:
            f = os.path.join(d, "data.dat")
            try:
                kind = SIZES.get(os.path.getsize(f) - HEAD)
                real = os.path.realpath(f)
                if not kind or real in seen:
                    continue
                with open(f, "rb") as h:
                    if not _ours(h.read()):
                        continue
            except OSError:
                continue
            seen.add(real)
            out.append(dict(path=f, name=_name(d), kind=kind, when=os.path.getmtime(f)))
    return sorted(out, key=lambda s: -s["when"])


def _name(folder):
    try:
        with open(os.path.join(folder, "SaveMeta.xbx"), "rb") as f:
            t = f.read().decode("utf-16", "replace")
        m = re.search(r"Name=(.*?)\s*(\([^()]*\))?\s*(\r|\n|$)", t)
        if m and m[1]:
            return m[1]
    except OSError:
        pass
    return os.path.basename(folder)


def _ours(data):
    """whether it's an MVP 06 save: its size, and where its player tables start"""
    return len(data) - HEAD in SIZES and _tables(data) is not None


def _tables(data):
    p = data[HEAD:]
    tags = [m.start() for m in re.finditer(re.escape(b"\x1b\x3c\x8f\xf5"), p[:0x150000]) if m.start() > 0x2000]
    if len(tags) < 16 or tags[3] + 0x5C + 12 * PLAYERS != tags[5]:
        return None
    return p, tags


def _keys(p, at, cap):
    most, n = struct.unpack_from("<2I", p, at - 8)
    if most != cap or n > cap:
        raise DraftError("its player list isn't one this reads")
    out = {}
    for i in range(n):
        key, row, again = struct.unpack_from("<3I", p, at + 12 * i)
        if row != again or row >= cap:
            raise DraftError("its player list is damaged")
        out[key] = row
    return out


def read06(path):
    """The class: every junior and senior on a team, best first."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise DraftError(f"the save can't be read ({e})")
    got = _tables(data) if len(data) - HEAD in SIZES else None
    if not got:
        raise DraftError("that isn't an MVP 06 dynasty or roster save")
    if hmac.new(b"\0" * 16, data[HEAD:], hashlib.sha1).digest() != data[0x14:0x28]:
        raise DraftError("its signature doesn't match: it's damaged")
    return players(*got)


def players(p, tags):
    rows = _keys(p, tags[3] + 0x5C, PLAYERS)
    people, versus = tags[5] + 4, (tags[6] + 4, tags[7] + 4)  # (against left-handers, then right-)
    pitching = tags[15] - 4 - 20 * PITCHERS
    prows = _keys(p, pitching - 12 * PITCHERS, PITCHERS)
    marks = [m.start() for m in re.finditer(re.escape(b"\x0d\xf0\xef\xbe"), p)]
    teams = (marks[1] + 4 if len(p) == 0x212800 else 0) + 0x1FFB
    out, names = [], set()
    for t in range(TEAMS):
        at = teams + TEAM_SIZE * t
        if struct.unpack_from("<I", p, at + 0xC0)[0] != 30:
            raise DraftError("its teams aren't where they should be")
        college = _text(p, at + 8, 48)
        for i in range(30):
            key = struct.unpack_from("<I", p, at + 0xC4 + 8 * i)[0]
            if key not in rows:
                continue
            o = people + 84 * rows[key]
            f = {n: _get(p, o, b) for n, b in _P.items()}
            first, last = _text(p, o + 56, 12)[:11], _text(p, o + 68, 16)[:15]
            if f["year"] not in YEARS or not last or (first, last) in names or re.search(r"[\t\r\n]", first + last):
                continue
            names.add((first, last))
            f.update(id=f"{key:08x} {first} {last}", first=first, last=last, college=college)
            if f["position"] == 9:  # (05 has no DH by position: where he could play, first base if nowhere)
                f["position"], f["second"] = (f["second"], 9) if 1 <= f["second"] <= 8 else (2, 9)
            f["pitcher"] = f["position"] in (0, 10)
            if f["pitcher"]:
                f["second"] = 10 - f["position"]
            n = min(f["stance"], 35)
            f["bats"], f["stance"] = min(f["bats"], 2), 66 + n if mod06("stance") else _STANCE[n]
            f["skin"] = min(f["skin"], 5)
            f["vs"] = [{n: _get(p, v + 16 * rows[key], b) for n, b in _B.items()} for v in versus]
            if any(v["left"] + v["center"] + v["right"] != 100 for v in f["vs"]):
                for v in f["vs"]:
                    v.update(left=40, center=20, right=40)
            if f["pitcher"]:
                if key not in prows:
                    continue
                q = pitching + 4 + 20 * prows[key]
                f["pitching"] = {n: _get(p, q, b) for n, b in _T.items()}
                n = min(f["pitching"]["delivery"], 26)
                f["pitching"]["delivery"] = 59 + n if mod06("delivery") else _DELIVERY[n]
                f["pitches"] = [_pitch(p, q, n, f["throws"]) for n in range(4)]
            f["score"] = _score(f)
            out.append(f)
    if not out:
        raise DraftError("there are no juniors or seniors in it")
    return sorted(out, key=lambda f: -f["score"])


def _pitch(p, at, n, throws):
    b = 27 + 25 * n + (n > 0)
    kind = _get(p, at, (b, 4))
    if not 1 <= kind <= 14:
        return dict(kind=0, movement=0, control=0, velocity=0, way=0)
    g = lambda o, w: _get(p, at, (b + o - (n > 0), w))
    usual = _WAY[kind]
    way = g(9, 3)
    if not way or kind == 8:  # (MVP 06 leaves some with none, and its freshmen's two-seamers run the wrong way)
        way = 8 - usual if throws else usual
    return dict(kind=kind, movement=g(5, 4), control=g(12, 7), velocity=g(19, 7), way=way)


def _score(f):
    """how good he is, to put the class in order"""
    if f["pitcher"]:
        t = f["pitching"]
        others = [q["control"] for q in f["pitches"] if q["kind"]]
        return (t["control"] + sum(others) / max(len(others), 1) + 6 * (t["velocity"] - 80) + 5 * len(others)
                + t["stamina"] * (0.5 if f["position"] == 0 else 0.2)) / 3
    bat = sum(v["contact"] + v["power"] for v in f["vs"]) / 4
    glove = (f["fielding"] + f["range"] + f["arm"] + f["accuracy"]) * 100 / 60
    return bat + glove * (0.5 if f["position"] in (1, 3, 5, 7) else 0.25) + f["speed"] * 0.2


def line(f):
    vs = f["vs"]
    c = lambda *v: ",".join(str(int(x)) for x in v)
    t = f.get("pitching")
    return "\t".join(("player", f["id"], f["first"], f["last"], re.sub(r"[\t\r\n]", " ", f["college"]),
                      c(f["year"], f["position"], f["second"], f["bats"], f["throws"], f["number"] % 100, f["height"],
                        f["weight"], f["skin"], f["stance"]),
                      c(*(f[r] for r in RATINGS)), c(*(v[n] for v in vs for n in ("contact", "power"))),
                      c(*(v[n] for v in vs for n in ("left", "center", "right"))),
                      c(*(t[n] for n in ("stamina", "pickoff", "control", "velocity", "delivery"))) if t else "",
                      c(*(q[n] for q in f["pitches"] for n in ("kind", "movement", "control", "velocity", "way")))
                      if t else ""))


# ---- the class files ----------------------------------------------------------------------------------------------
def _path(root, dynasty, used=False):
    return os.path.join(root, FOLDER, dynasty + ("-used.txt" if used else ".txt"))


def _lines(path):
    try:
        with open(path, encoding="latin-1", newline="") as f:
            return [x.rstrip("\r").split("\t") for x in f.read().split("\n") if x]
    except OSError:
        return []


def set_class(root, dynasty, people, source):
    os.makedirs(os.path.join(root, FOLDER), exist_ok=True)
    text = "\n".join(["MVP05-Plus draft class", "from\t" + re.sub(r"[\t\r\n]", " ", source)] + [line(f) for f in people])
    p = _path(root, dynasty)
    with open(p + ".part", "w", encoding="latin-1", errors="replace", newline="\n") as f:
        f.write(text + "\n")
    os.replace(p + ".part", p)


def used(root, dynasty):
    """[{winter, key, id, first, last, college, year, position}] everyone drafted out of a class, by the game's list"""
    out = []
    for f in _lines(_path(root, dynasty, True)):
        if len(f) == 8 and f[0].isdigit():
            try:
                out.append(dict(winter=int(f[0]), key=int(f[1], 16), id=f[2], first=f[3], last=f[4], college=f[5],
                                year=int(f[6]), position=int(f[7])))
            except ValueError:
                pass
    return out


def current(root, dynasty):
    """The class a dynasty has: {source, players: [{id, first, last, college, year, position, bats, throws}] still
    to come, used: how many have}, or None."""
    rows = _lines(_path(root, dynasty))
    if not rows:
        return None
    gone = {u["id"] for u in used(root, dynasty)}
    people = []
    for f in rows:
        if len(f) == 11 and f[0] == "player" and f[1] not in gone:
            v = [int(x) for x in f[5].split(",")]
            people.append(dict(id=f[1], first=f[2], last=f[3], college=f[4], year=v[0], position=v[1], bats=v[3],
                               throws=v[4]))
    return dict(source=next((f[1] for f in rows if f[0] == "from" and len(f) > 1), ""), players=people, used=len(gone))


def remove(root, dynasty):
    """The class taken away (who was drafted out of it stays noted, so nobody comes back with the next one)."""
    try:
        os.remove(_path(root, dynasty))
    except FileNotFoundError:
        pass


def colleges(root, dynasty):
    return {u["key"]: (u["first"], u["last"], u["college"], u["year"], u["winter"]) for u in used(root, dynasty)}


def carry(root, old, new):
    """a save under a new name keeps its class (saves05.carry_history)"""
    for u in (False, True):
        a, b = _path(root, old, u), _path(root, new, u)
        if os.path.isfile(a):
            with open(a, "rb") as f, open(b, "wb") as g:
                g.write(f.read())
        elif os.path.isfile(b):
            os.remove(b)
