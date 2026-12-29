"""Saves from a modded database, whose player lists don't have the game's blank player ("Default Default"): his key is
also the tag in front of every table, so the tables were counted one off. Each sample save is made into one (his key
taken out of the lists for the one after it), then converted and read as the unchanged save is.
python tests/test_modded_lists.py <samples folder> <game folder (for its database)>"""
import contextlib
import io
import os
import struct
import sys
import tempfile

import dynasty05 as DY
import editor05 as E
import gcroster05 as G
import news05 as N
import rosters05 as RO
import saves05 as S

SAMPLES, ROOT = sys.argv[1], sys.argv[2]
KEY = 0xF58F3C1B
bad = []


def check(what, ok):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        bad.append(what)


def quiet(f, *a):
    with contextlib.redirect_stdout(io.StringIO()):
        return f(*a)


def data(name):
    with open(os.path.join(SAMPLES, name), "rb") as f:
        return f.read()


def modded(x, big=False):
    """x with the blank player's key changed in its lists (the managers', the players' and the pitchers' stats)"""
    with DY._in_lib():
        import tablesconv as T
        t = T.tags(bytes(x), T.TG if big else T.TX)
    x, e = bytearray(x), ">I" if big else "<I"
    assert len(set(t)) == 25
    for k in (0, 7, 17):
        assert struct.unpack_from(e, x, t[k])[0] == KEY
        struct.pack_into(e, x, t[k], KEY + 1)
    with DY._in_lib():
        u = T.tags(bytes(x), T.TG if big else T.TX)
    check("the tables are found without him", [a for i, a in enumerate(u) if i not in (0, 7, 17)] ==
          [a for i, a in enumerate(t) if i not in (0, 7, 17)])
    return bytes(x)


def same_but_key(a, b, big):
    """b is a with the three keys changed (and the numbers that sum them up)"""
    diff = [i for i in range(min(len(a), len(b))) if a[i] != b[i]]
    return len(a) == len(b) and 3 <= len(diff) <= 3


# rosters: Xbox to the GameCube and back, PS2 and PC through the Xbox
xb, gc = data("xb_roster.dat"), data("gc_roster.gci")
body = RO.read(xb).body
mod = modded(bytes(G.XB_HEAD) + body)[G.XB_HEAD:]
plain_gc = quiet(G.convert_body_to_gc, body, quiet(G.read_gc, gc)[0])
mod_gc = quiet(G.convert_body_to_gc, mod, quiet(G.read_gc, gc)[0])
check("a modded roster to the GameCube", same_but_key(plain_gc, mod_gc, True))
check("and back again", quiet(G.convert_body, mod_gc, body) == mod)
check("onto a modded GameCube roster", quiet(G.convert_body_to_gc, body, mod_gc) == plain_gc)
for name in ("ps2_roster.psu", "pc_roster.sav"):
    s = RO.read(data(name))
    x = RO.convert_body(s.body, s.platform, RO.XBOX)
    out = quiet(G.convert_body_to_gc, modded(bytes(G.XB_HEAD) + x)[G.XB_HEAD:], quiet(G.read_gc, gc)[0])
    check(f"{name}, modded, to the GameCube", same_but_key(quiet(G.convert_body_to_gc, x, quiet(G.read_gc, gc)[0]), out, True))

# a roster and a dynasty in the Save Editor, and the dynasty in League News
C, _ = S._lib()


def folder(b):
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "data.dat"), "wb") as f:
        f.write(b)
    return d


mod_save = RO.to_xbox(RO.Save(RO.XBOX, None, mod), xb)
a, b = E.open_save(folder(xb)), E.open_save(folder(mod_save))
some = [k for k in a._rows() if k in b._rows() and k in a.save["names"]][:400]
check("the Save Editor reads a modded roster", len(some) == 400 and all(
    a.name(k) == b.name(k) and a.ratings(k) == b.ratings(k) and a.pitches(k) == b.pitches(k) and a.details(k) == b.details(k)
    for k in some))

# dynasties: the PS2, the PC and the GameCube, there and back, and League News' reader
import pcdynasty05 as PC  # noqa: E402
import ps2dynasty05 as P2  # noqa: E402


def payload(b):
    return bytes(C.parse_xbox(b)["payload"])


for name in ("xb_dyn.dat", "xb_dyn2.dat", "xb_dyn_played.dat"):
    raw = data(name)
    x = payload(raw)
    y = modded(x)
    for what, there, back, tpl in (("PS2", P2.convert_body_to_ps2, P2.convert_body, P2.read(data("ps2_dyn.psu"))),
                                   ("PC", PC.convert_body_to_pc, PC.convert_body, PC.read(data("pc_dyn.sav")))):
        tpl = tpl["body"]
        one, two = there(x, tpl), there(y, tpl)
        check(f"{name}, modded, to the {what}", same_but_key(one, two, False))
        first, again = back(one, x), back(two, y)
        check(f"{name}, modded, back from the {what}", same_but_key(first, again, False))
    one = E.open_save(folder(raw))
    two = E.open_save(folder(raw))
    two.x[:] = y
    two = E.open_save(folder(two.built()))  # (signed again)
    db = N.Database(ROOT)
    some = [k for k in one._rows() if k in two._rows() and k in one.save["names"]][:400]
    check(f"{name}, modded, in the Save Editor and League News", len(some) == 400 and all(
        one.name(k) == two.name(k) and one.ratings(k) == two.ratings(k) and one.pitches(k) == two.pitches(k) and
        one.contract(k) == two.contract(k) for k in some if k in one.save["placed"]) and
        {k: v for k, v in one.save["names"].items() if k != KEY} == {k: v for k, v in two.save["names"].items() if k != KEY + 1})
print("done" if not bad else f"{len(bad)} failed")
sys.exit(1 if bad else 0)
