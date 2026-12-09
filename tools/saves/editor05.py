"""Save Editor: players' records in an Xbox dynasty save (data.dat) changed, with the game closed.

  open_save(folder)                     an Editor on the save in that folder (its signature checked)
  Editor.find(text)                     [(key, name)] of the players whose names have the text in them
  Editor.pitches(key)                   his pitching ratings, as League News reads them, or None for a hitter
  Editor.set_pitch(key, slot, kind, movement, control, velocity)
                                        one of pitches 2-5 (slot 0-3) set: its type (editor05.PITCHES), its movement
                                        (0-15, as the record keeps it) and its control and velocity (0-99)
  Editor.restore_pitches(key, other)    his pitches 2-5 as another save of the dynasty has them (an earlier one:
                                        Tim Wakefield's knuckleball, which the game took from him in the 2008 spring)
  Editor.write(root, folder, why)       the changed save signed and written, backed up first (Saves > Backups)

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
PITCH_BITS = (59, 164)  # (pitches 2-5, their types to the last velocity: what restore_pitches copies)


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
            raise EditError("the Save Editor works on dynasty saves")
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
        return at, int.from_bytes(self.x[at:at + 20], "little")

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
        return dict(stamina=f(32), fastball=dict(control=f(45), velocity=f(52)), pitches=out)

    def set_pitch(self, k, slot, kind, movement, control, velocity):
        if not 0 <= slot < 4:
            raise EditError("a pitcher has four pitches besides his fastball (slots 0-3)")
        if kind and kind not in PITCHES:
            raise EditError(f"no pitch type {kind}")
        at, v = self._bits(k)
        p, t = SLOTS[slot]
        v &= ~(15 << t)
        v |= (kind & 15) << t
        for off, val, top in ((0, movement, 15), (7, control, 99), (14, velocity, 99)):
            if not 0 <= val <= top:
                raise EditError(f"{val} is out of range (0-{top})")
            v &= ~(127 << (p + off))
            v |= (val & 127) << (p + off)
        self.x[at:at + 20] = v.to_bytes(20, "little")
        self.changed.append(f"{self.name(k)}: pitch {slot + 2} set to {PITCHES.get(kind, 'none')}")

    def restore_pitches(self, k, other):
        """his pitches 2-5 copied from another Editor (an earlier save of the same dynasty)"""
        at, v = self._bits(k)
        _, w = other._bits(k)
        lo, hi = PITCH_BITS
        mask = ((1 << (hi - lo)) - 1) << lo
        v = (v & ~mask) | (w & mask)
        self.x[at:at + 20] = v.to_bytes(20, "little")
        self.changed.append(f"{self.name(k)}: pitches restored from {other.meta.get('name', 'another save')}")

    # ---- writing --------------------------------------------------------------------------------------------
    def built(self):
        C, _ = S._lib()
        out = C.build_xbox(self.file, dict(name=self.meta["name"], typ=self.meta["typ"], flags=self.meta["flags"],
                                           payload=bytes(self.x)))
        if not C.verify_xbox(out):
            raise EditError("the changed save didn't pass its signature check; nothing written")
        return out

    def write(self, root, why="Save Editor changes"):
        S._check_not_running()
        out = self.built()
        b = S.backup_folder(root, self.folder, why)
        dat = os.path.join(self.folder, "data.dat")
        with open(dat + ".part", "wb") as f:
            f.write(out)
        os.replace(dat + ".part", dat)
        return b


def open_save(folder):
    return Editor(folder)
