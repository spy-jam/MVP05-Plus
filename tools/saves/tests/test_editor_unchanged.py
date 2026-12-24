"""Save Editor: saving a player with nothing changed changes nothing in the save, and what an earlier version got wrong
stays right: the way a pitch breaks (and pitchers it was wiped from put back), long contracts, a roster save's year, a
101 fastball, spreadsheets as Excel writes them.
python tests/test_editor_unchanged.py <save folder> [<save folder> ...]   (dynasties, owner modes and roster saves)"""
import datetime
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import editor05 as E  # noqa: E402

way = lambda e, k, j: (e._bits(k)[1] >> (E.SLOTS[j][0] + 4)) & 7


def resave(e, k):
    """each of the editor's Save buttons on player k, with what it shows"""
    e.set_ratings(k, **e.ratings(k))
    i = e.info(k)
    e.set_info(k, **i)
    e.set_positions(k, *e.positions(k))
    e.set_details(k, **e.details(k))
    q = e.pitches(k)
    if q:
        e.set_pitching(k, q["stamina"], q["fastball"]["control"], q["fastball"]["velocity"])
        for j, z in enumerate(q["pitches"]):
            if z:
                e.set_pitch(k, j, z["kind"], E.movement_kept(E.movement_shown(z["movement"])), z["control"], z["velocity"])
            else:
                e.set_pitch(k, j, 0, 0, 0, 0)
    if not e.rosters:
        s = e.status(k)
        e.set_status(k, s["level"], s["role"])
        c = e.contract(k)
        if c and k in e.save["placed"]:
            e.set_contract(k, *c)


for src in sys.argv[1:]:
    e = E.Editor(src)
    base = bytes(e.x)
    n = 0
    for k, row in e._rows().items():
        if row < 3250 and k in e.save["names"]:
            resave(e, k)
            n += 1
    assert e.x == base, "an unchanged player was changed"
    assert not e.settle_breaks(), "a pitcher of the game's taken for a damaged one"
    pits = [k for k in e._prows() if k in e.save["names"] and e.pitches(k) and
            any(z and z["kind"] in E.BREAK_NEVER_0 for z in e.pitches(k)["pitches"])]
    # a pitcher as Beta 4.1 left him: put back by the next change of any kind
    g = next(k for k in pits if e.pitches(k)["pitches"][0]["kind"] == 6)
    at, v = e._bits(g)
    for p, _ in E.SLOTS:
        v &= ~(7 << (p + 4))
    e.x[at:at + 24] = v.to_bytes(24, "little")
    e.set_personality(g, (e.personality(g) + 1) % 4) if not e.rosters else e.set_name(g, "New", "Name")
    last = e.changed[-1]
    e.built()
    left = e.info(g)["throws"] == 1
    assert way(e, g, 0) == (2 if left else 6) and e.changed[-1] == last and "break" in e.changed[0], e.changed
    e.set_pitch(g, 0, 9, 8, 70, 90)  # (a new type breaks its own way, and the other hand's way from the other hand)
    assert way(e, g, 0) == (1 if left else 7)
    i = e.info(g)
    e.set_info(g, **dict(i, throws=1 - i["throws"]))
    assert way(e, g, 0) == (7 if left else 1)
    e.set_pitching(g, 80, 80, 101)
    # with the game's folder: exactly as a backup of the save had them, the newest that still does
    root = tempfile.mkdtemp()
    sid = os.path.basename(src.rstrip("/"))
    for n_, wipe in (("2026-01-01 10-00-00", False), ("2026-01-02 10-00-00", True)):
        f_ = os.path.join(root, "save backups", n_, "E", "UDATA", E.S.TITLE, sid)
        shutil.copytree(src, f_)
        if wipe:
            w = E.Editor(f_)
            at, v = w._bits(g)
            for p, _ in E.SLOTS:
                v &= ~(7 << (p + 4))
            w.x[at:at + 24] = v.to_bytes(24, "little")
            w.settle_breaks = lambda root=None: []
            open(os.path.join(f_, "data.dat"), "wb").write(w.built())
    e, was = E.Editor(f_), E.Editor(src)
    assert way(e, g, 0) == 0 and way(was, g, 0)
    assert e.settle_breaks(root) == [e.name(g)] and e.x == was.x, "not as the backup had them"
    # spreadsheets: Excel's own encoding, semicolons, a cell past the last column
    e = E.Editor(src)
    d = tempfile.mkdtemp()
    a = os.path.join(d, "a.csv")
    e.export_csv(a)
    rows = open(a, encoding="utf-8-sig").read().splitlines()
    k = int(rows[1].split(",")[0], 16)
    sp = rows[0].split(",").index("Speed")
    f = rows[1].split(",")
    f[sp] = "41" if f[sp] != "41" else "42"
    f[1] = "Jos\xe9"
    for sep in ",;":
        e = E.Editor(src)
        with open(a, "w", encoding="cp1252", newline="") as out:
            out.write(rows[0].replace(",", sep) + "\r\n" + sep.join(f) + sep + "extra\r\n")
        assert e.import_csv(a) == (1, []) and e.ratings(k)["speed"] == int(f[sp])
    open(a, "w").write("one,two\n1,2\n")
    try:
        e.import_csv(a)
        raise AssertionError("not a ratings list")
    except E.EditError:
        pass
    if e.rosters:
        assert e._year() == 2005, e._year()
    print(os.path.basename(src.rstrip("/")), e.kind, n, "players ok")
