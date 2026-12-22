"""Console Patcher: MVP05-Plus's schedules, season length and some of its Dynasty Adjustments written into a console
copy of MVP Baseball 2005, for Dolphin or Swiss (GameCube), xemu or an Xbox (Xbox) and PCSX2 (PS2).

  open_target(path)          what's there: an Xbox image or folder, a GameCube image, a PS2 image
  available(platform)        the options that platform takes
  patch(path, dest, options) a patched copy at dest (an image), or the folder itself (its changed files kept first as
                             <name>.orig, and put back first when it's patched again); [what was done, ...]

options: schedule (three season files, as schedules.season_files gives them), games (the season's length; taken from
the schedule when one is given), goals (dynasty goals sized for the season), five_man, rest_max, cpu_rest_fix,
trainer, budget_growth, energy_recovery.

Each change to the game's code checks the bytes it replaces first: a different build, or one already patched another
way, is refused before anything is written. Files on a disc image are rewritten where they are when they fit, or
added at the image's end (the directory entry pointed there) when they don't.
"""
import os
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (HERE, os.path.join(HERE, "..", "saves")):
    if p not in sys.path:
        sys.path.insert(0, p)

import discs as D  # noqa: E402
import schedules as S  # noqa: E402

SCHEDULE = "data/database/schedule.big"
DATAFILE = "data/datafile/datafile.big"
SECTOR = 2048


class PatchError(Exception):
    pass


ALREADY = ("this disc's season length was patched before, so patching it again would size the dynasty goals twice: "
           "patch a copy of your original disc")


# ---------------------------------------------------------------- what each platform takes

OPTIONS = {
    "xbox": ("schedule", "games", "goals", "five_man", "rest_max", "cpu_rest_fix", "trainer", "budget_growth",
             "energy_recovery"),
    "gamecube": ("schedule", "games", "goals", "five_man"),
    "ps2": ("schedule", "goals"),  # (no code patches yet: the season's length stays 162)
}
NAMES = {"xbox": "Xbox", "gamecube": "GameCube", "ps2": "PS2"}


def available(platform):
    return OPTIONS[platform]


def detect(path):
    """'xbox', 'gamecube' or 'ps2' for an image or folder, or PatchError"""
    if os.path.isdir(path):
        D.XboxFolder(path)  # (raises when there's no default.xbe)
        return "xbox"
    with open(path, "rb") as f:
        head = f.read(0x440)
    if len(head) >= 0x20 and struct.unpack_from(">I", head, 0x1C)[0] == 0xC2339F3D:
        return "gamecube"
    for opener, name in ((D.open_xbox, "xbox"), (D.open_ps2, "ps2")):
        try:
            opener(path).close()
            return name
        except D.DiscError:
            continue
    raise PatchError("that isn't an MVP Baseball 2005 disc image (Xbox, GameCube or PS2) or Xbox game folder. "
                     "Compressed images (.rvz, .gcz, .chd) need converting to .iso first.")


def open_target(path):
    """(platform, disc) after checking it's MVP 2005 for that console"""
    platform = detect(path)
    try:
        disc = {"xbox": D.open_xbox, "gamecube": D.open_gamecube, "ps2": D.open_ps2}[platform](path)
    except D.DiscError as e:
        raise PatchError(str(e))
    return platform, disc


# ---------------------------------------------------------------- Xbox code patches (default.xbe, by address)

XBOX_CAVE = (0x443464, 0x443468, 0x44346C)  # int3 padding at the end of .text: room for three constants


def _f32(x):
    return struct.pack("<f", x)


def _jmp_ops(va, old_target, new_target):
    """the 4-byte operand of an instruction at va addressing old_target, changed to new_target"""
    return va, struct.pack("<I", old_target), struct.pack("<I", new_target)


def xbox_patches(o):
    """[(address, old bytes, new bytes, what)] for options o"""
    out = []
    games = o.get("games")
    if games and games != 162:
        out.append((0x19D1A3, struct.pack("<I", 162), struct.pack("<I", games),
                    f"the season is {games} games (it goes on to the playoffs by itself)"))
        if o.get("goals"):
            out.append((0x5B8C30, _f32(486.0), _f32(3.0 * games),
                        f"win-percentage goal: checked over 3 x {games} games"))
    if o.get("five_man"):
        # pitchers' daily rest (0x44A4E0): 10 + 15% of stamina + up to (rating - 70) / 30 x 5 at random, halved
        out += [(0x44A539, b"\x0a", b"\x05", "pitchers' rest: 5 a day instead of 10"),
                _jmp_ops(0x44A505, 0x5901B4, 0x58EADC) + ("pitchers' rest: half the random bonus (2.5)",),
                (XBOX_CAVE[0], b"\xcc" * 4, _f32(-0.075), "pitchers' rest: 7.5% of stamina (the constant)"),
                _jmp_ops(0x44A52A, 0x592AD8, XBOX_CAVE[0]) + ("pitchers' rest: 7.5% of stamina instead of 15%",)]
    n = o.get("rest_max")
    if n and n != 2:
        if not 1 <= n <= 9:
            raise PatchError("a CPU club rests 1 to 9 a game")
        out.append((0x1D050F, b"\x02", bytes([n]), f"CPU clubs rest up to {n} tired regulars a game"))
    if o.get("cpu_rest_fix"):
        # 0x1A72D0's column (level - 1) / 2 (always 0) made the level itself: dec eax and sar eax,1 taken out
        out += [(0x1A72D6, b"\x48", b"\x90", "CPU resting: less late in the season (1 of 2)"),
                (0x1A72DC, b"\xd1\xf8", b"\x90\x90", "CPU resting: least in the playoffs (2 of 2)")]
    t = o.get("trainer")
    if t:
        if not 40 <= t <= 100:
            raise PatchError("a trainer's rating is 40 to 100")
        # 0x1C6C20: every club's trainer rated t (both of its paths through the <70 branch, its constant 1/34
        # made 1/30 when t is 70 or more): push t - 70 / pop eax in place of add eax,-70
        f = 1 / 30 if t >= 70 else 1 / 34
        out += [(0x1C6E8F, b"\x7c", b"\xeb", "trainers: one rating for every club (1 of 3)"),
                (0x1C6EA2, b"\x83\xc0\xba", bytes([0x6A, (t - 70) & 0xFF, 0x58]),
                 "trainers: one rating for every club (2 of 3)"),
                (0x5AEB34, _f32(1 / 34), _f32(f), f"trainers: every club's trainer rated {t} (3 of 3)")]
    g = o.get("budget_growth")
    if g is not None and g != 60:
        if not 0 <= g <= 60:
            raise PatchError("CPU budget growth is 0 to 60 ($100K steps)")
        out.append((0x636004, struct.pack("<I", 60), struct.pack("<I", g),
                    f"CPU clubs' budgets grow ${g / 10:g}M a spring"))
    e = o.get("energy_recovery")
    if e and e != 30:
        if not 5 <= e <= 60:
            raise PatchError("energy recovery is 5 to 60")
        out += [(XBOX_CAVE[1], b"\xcc" * 4, _f32(float(e)), "energy recovery (the constant)"),
                _jmp_ops(0x4609B8, 0x58E2A0, XBOX_CAVE[1]) + (f"players get back {e} energy on a day off",)]
    return out


def xbe_offset(xbe_head, va):
    base = struct.unpack_from("<I", xbe_head, 0x104)[0]
    n = struct.unpack_from("<I", xbe_head, 0x11C)[0]
    sh = struct.unpack_from("<I", xbe_head, 0x120)[0] - base
    for i in range(n):
        _, sva, vsize, raw, rsize = struct.unpack_from("<IIIII", xbe_head, sh + 56 * i)
        if sva <= va < sva + min(vsize, rsize):
            return raw + va - sva
    raise PatchError(f"{va:#x} isn't in the game's program")


def _patch_bytes(f, base, head, todo_list, where):
    """the byte patches into the file f (the program at base); all checked before any is written"""
    done, todo = [], []
    for va, old, new, what in todo_list:
        at = base + where(head, va)
        f.seek(at)
        now = f.read(len(old))
        if now == new:
            done.append(what + " (already)")
        elif now == old:
            todo.append((at, new, what))
        else:
            raise PatchError(f"this game's program isn't the one these patches are for ({va:#x}: {now.hex()}, "
                             f"expected {old.hex()}); nothing was changed. Patch a copy of the original disc.")
    for at, new, what in todo:
        f.seek(at)
        f.write(new)
        done.append(what)
    return done


# ---------------------------------------------------------------- files on an image: where their entries are

def _gc_entries(f):
    """{path: (entry offset in the image, data offset, size)} from a GameCube image's FST"""
    f.seek(0)
    h = f.read(0x440)
    fst, fst_size = struct.unpack_from(">II", h, 0x424)
    f.seek(fst)
    t = f.read(fst_size)
    count = struct.unpack_from(">I", t, 8)[0]
    names = 12 * count
    out, stack = {}, [(count, "")]
    for i in range(1, count):
        while i >= stack[-1][0]:
            stack.pop()
        w, a, b = struct.unpack_from(">III", t, 12 * i)
        o = names + (w & 0xFFFFFF)
        nm = t[o:t.index(b"\0", o)].decode("latin-1").lower()
        if w >> 24:
            stack.append((b, stack[-1][1] + nm + "/"))
        else:
            out[stack[-1][1] + nm] = (fst + 12 * i, a, b)
    return out


def _xbox_entries(f, size):
    """(partition base, {path: (entry offset, data offset, size)}) from an Xbox image's XDVDFS"""
    for base in D.XBOX_PARTITIONS:
        vd = base + 32 * SECTOR
        if vd + SECTOR > size:
            continue
        f.seek(vd)
        h = f.read(SECTOR)
        if h[:20] == D.XDVDFS_MAGIC and h[0x7EC:0x800] == D.XDVDFS_MAGIC:
            break
    else:
        raise PatchError("no Xbox file system found")
    out, seen = {}, set()

    def walk(sector, length, prefix):
        if not length or sector in seen:
            return
        seen.add(sector)
        at = base + sector * SECTOR
        f.seek(at)
        table = f.read(length)
        todo = [0]
        while todo:
            o = todo.pop()
            if o + 14 > len(table):
                continue
            left, right, start, ln, attr, nlen = struct.unpack_from("<HHIIBB", table, o)
            if left == 0xFFFF and right == 0xFFFF:
                continue
            name = table[o + 14:o + 14 + nlen].decode("latin-1").lower()
            if left:
                todo.append(left * 4)
            if right:
                todo.append(right * 4)
            if attr & 0x10:
                walk(start, ln, prefix + name + "/")
            else:
                out[prefix + name] = (at + o, base + start * SECTOR, ln)
    root, rsize = struct.unpack_from("<II", h, 20)
    walk(root, rsize, "")
    return base, out


def _iso_entries(f):
    """{path: (record offset, data offset, size)} from a PS2 image's ISO 9660"""
    f.seek(16 * SECTOR)
    pvd = f.read(SECTOR)
    out, seen = {}, set()

    def walk(rec, prefix):
        ext, size = struct.unpack_from("<I", rec, 2)[0], struct.unpack_from("<I", rec, 10)[0]
        if ext in seen:
            return
        seen.add(ext)
        f.seek(ext * SECTOR)
        data = f.read(size)
        o = 0
        while o < len(data):
            n = data[o]
            if n == 0:
                o = (o // SECTOR + 1) * SECTOR
                continue
            r = data[o:o + n]
            raw = r[33:33 + r[32]]
            if raw not in (b"\0", b"\1"):
                name = raw.decode("latin-1").split(";")[0].rstrip(".").lower()
                if r[25] & 2:
                    walk(r, prefix + name + "/")
                else:
                    out[prefix + name] = (ext * SECTOR + o, struct.unpack_from("<I", r, 2)[0] * SECTOR,
                                          struct.unpack_from("<I", r, 10)[0])
            o += n
    walk(pvd[156:156 + 34], "")
    return out


def _replace_file(f, platform, path, data, entries, xbox_base=0):
    """data in place of the file at path on the image f: where it is when it fits its room, else at the image's end"""
    if path not in entries:
        raise PatchError(f"the disc has no {path}")
    rec, at, size = entries[path]
    f.seek(0, 2)
    end = f.tell()
    if platform == "gamecube":
        nexts = [a for _, a, _ in entries.values() if a > at]
        room = (min(nexts) if nexts else end) - at
    else:
        room = (size + SECTOR - 1) // SECTOR * SECTOR
    moved = len(data) > room
    if moved:
        align = 0x8000 if platform == "gamecube" else SECTOR
        at = (end + align - 1) // align * align
    f.seek(at)
    f.write(data)
    if moved and platform != "gamecube":  # (whole sectors, so the image stays a whole number of them)
        f.write(b"\0" * (-len(data) % SECTOR))
    if platform == "gamecube":
        f.seek(rec + 4)
        f.write(struct.pack(">II", at, len(data)))
    elif platform == "xbox":
        f.seek(rec + 4)
        f.write(struct.pack("<II", (at - xbox_base) // SECTOR, len(data)))
    else:
        ext = at // SECTOR
        f.seek(rec + 2)
        f.write(struct.pack("<I", ext) + struct.pack(">I", ext) + struct.pack("<I", len(data)) +
                struct.pack(">I", len(data)))
        if moved:  # the volume's size (the primary volume descriptor)
            f.seek(0, 2)
            sectors = f.tell() // SECTOR
            f.seek(16 * SECTOR + 80)
            f.write(struct.pack("<I", sectors) + struct.pack(">I", sectors))
    entries[path] = (rec, at, len(data))
    return moved


# ---------------------------------------------------------------- the files' new contents

def new_schedule(big, texts):
    """the disc's schedule.big with its three MLB season files replaced (the minors and spring training kept)"""
    S.check_season(texts)
    base = S.read_big(big)
    swap = dict(zip(S.SEASON_FILES, texts))
    if not all(n in dict(base) for n in S.SEASON_FILES):
        raise PatchError("the disc's schedule.big doesn't have the three season files")
    out = S.write_big([(n, S.refpack(swap[n]) if n in swap else d) for n, d in base])
    check = dict(S.read_big(out))
    if [S.unpacked(check[n]) for n in S.SEASON_FILES] != list(texts):
        raise PatchError("the new schedule.big didn't read back right; nothing was changed")
    return out


def new_datafile(big, games):
    import gciso
    try:
        data, n = gciso.goals_datafile(big, games)
    except gciso.IsoError as e:
        raise PatchError(str(e))
    return data, n


# ---------------------------------------------------------------- the whole job

def plan(platform, options):
    """the options cleaned for the platform: (options, notes)"""
    o = {k: v for k, v in options.items() if k in OPTIONS[platform] and v not in (None, False)}
    notes = []
    if o.get("schedule"):
        games = S.check_season(list(o["schedule"]))
        o["games"] = games
    games = o.get("games")
    if platform == "ps2" and games and games != 162:
        raise PatchError("on PS2 the season's length can't be changed yet, so a shorter schedule would stop at its "
                         "end: pick a 162-game schedule")
    if games is not None and not 12 <= games <= 162:
        raise PatchError("a season is 12 to 162 games")
    if o.get("goals") and not (games and games != 162):
        o.pop("goals")
    if o.get("trainer"):
        notes.append("Trainers apply to owner mode too on a console.")
    return o, notes


def patch(path, dest, options, progress=None):
    """Patches a copy of the image at path into dest (or the Xbox folder path itself, dest None). [what was done]"""
    platform = detect(path)
    o, notes = plan(platform, options)
    if not o:
        raise PatchError("nothing to change: pick a schedule or an option")
    if os.path.isdir(path):
        return notes + _patch_folder(path, o)
    if not dest or os.path.abspath(dest) == os.path.abspath(path):
        raise PatchError("pick where the patched copy goes (your original stays as it is)")
    with open_target(path)[1] as disc:  # (checks it's MVP 2005 first)
        big = disc.read(SCHEDULE) if o.get("schedule") else None
        dfile = disc.read(DATAFILE) if o.get("goals") else None
    new_big = new_schedule(big, o["schedule"]) if big else None
    new_df, n_goals = new_datafile(dfile, o["games"]) if dfile else (None, 0)
    _copy(path, dest + ".part", progress)
    done = []
    try:
        with open(dest + ".part", "r+b") as f:
            f.seek(0, 2)
            size = f.tell()
            if platform == "gamecube":
                import gciso
                dol_at, dol_head = gciso.check(f)
                f.seek(dol_at + gciso._file_offset(dol_head, gciso.SEASON_AT))
                if struct.unpack(">I", f.read(4))[0] != gciso.LI_R3 | 162:
                    raise PatchError(ALREADY)
                try:
                    done += gciso._patch(f, dol_at, dol_head, gciso.patches(
                        o.get("games") if o.get("games") != 162 else None, bool(o.get("five_man"))))
                except gciso.IsoError as e:
                    raise PatchError(str(e))
                entries, xb = _gc_entries(f), 0
            elif platform == "xbox":
                xb, entries = _xbox_entries(f, size)
                _, xbe_at, xbe_size = entries["default.xbe"]
                f.seek(xbe_at)
                head = f.read(0x1000)
                f.seek(xbe_at + xbe_offset(head, 0x19D1A3))
                if f.read(4) != struct.pack("<I", 162):
                    raise PatchError(ALREADY)
                todo = xbox_patches(o)
                if todo:
                    done += _patch_bytes(f, xbe_at, head, todo, xbe_offset)
            else:
                entries, xb = _iso_entries(f), 0
            if new_big:
                moved = _replace_file(f, platform, SCHEDULE, new_big, entries, xb)
                done.append(f"the schedule: {o['games']} games a team, all three dynasty years" +
                            (" (added at the disc's end)" if moved else ""))
            if new_df:
                moved = _replace_file(f, platform, DATAFILE, new_df, entries, xb)
                done.append(f"dynasty goals sized for {o['games']} games ({n_goals} targets)" +
                            (" (added at the disc's end)" if moved else ""))
        _verify(dest + ".part", platform, new_big, new_df)
        os.replace(dest + ".part", dest)
    except BaseException:
        try:
            os.remove(dest + ".part")
        except OSError:
            pass
        raise
    return notes + done


def _copy(src, dst, progress):
    total = os.path.getsize(src)
    done = 0
    with open(src, "rb") as i, open(dst, "wb") as out:
        while True:
            b = i.read(D.CHUNK * 8)
            if not b:
                break
            out.write(b)
            done += len(b)
            if progress:
                progress(done, total)


def _verify(path, platform, new_big, new_df):
    """the patched image read back as a disc: its files as they were written"""
    opener = {"xbox": D.XboxImage, "gamecube": D.GameCubeImage, "ps2": D.Iso9660Image}[platform]
    with opener(path) as d:
        if new_big is not None and d.read(SCHEDULE) != new_big:
            raise PatchError("the patched disc's schedule didn't read back right; nothing was kept")
        if new_df is not None and d.read(DATAFILE) != new_df:
            raise PatchError("the patched disc's tuning didn't read back right; nothing was kept")


def _patch_folder(path, o):
    """an Xbox game folder patched where it is: each changed file kept first as <name>.orig (and put back from it
    before patching again, so the patches always start from the game's files)"""
    folder = D.XboxFolder(path)
    root = folder.path

    restore_folder(root)  # (last time's changes undone first)

    def original(rel):
        p = os.path.join(root, *rel.split("/"))
        shutil.copyfile(p, p + ".orig")
        return p

    D.open_xbox(root).close()
    done = []
    todo = xbox_patches(o)
    if todo:
        with open(original("default.xbe"), "r+b") as f:
            head = f.read(0x1000)
            done += _patch_bytes(f, 0, head, todo, xbe_offset)
    if o.get("schedule"):
        p = original(SCHEDULE)
        with open(p, "rb") as f:
            data = new_schedule(f.read(), o["schedule"])
        with open(p + ".new", "wb") as f:
            f.write(data)
        os.replace(p + ".new", p)
        done.append(f"the schedule: {o['games']} games a team, all three dynasty years")
    if o.get("goals"):
        p = original(DATAFILE)
        with open(p, "rb") as f:
            data, n = new_datafile(f.read(), o["games"])
        with open(p + ".new", "wb") as f:
            f.write(data)
        os.replace(p + ".new", p)
        done.append(f"dynasty goals sized for {o['games']} games ({n} targets)")
    return done


def restore_folder(path):
    """an Xbox folder's files put back from their .orig copies; [files]"""
    root = D.XboxFolder(path).path
    back = []
    for d, _, fs in os.walk(root):
        for n in fs:
            if n.endswith(".orig"):
                p = os.path.join(d, n)
                os.replace(p, p[:-5])
                back.append(os.path.relpath(p[:-5], root))
    return back
