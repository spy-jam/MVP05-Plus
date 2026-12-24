"""Console Patcher on made-up disc images holding the real game files it changes.
python tests/test_consolepatch.py <tools/installer> <default.xbe> <schedule.big> <datafile.big> <Start.dol> <SLUS_211.35>"""
import ast, os, shutil, struct, sys, tempfile, random
HERE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "saves"))
import discs, schedules as SC, schedgen as G, consolepatch as CP

XBE, BIG, DFILE = (open(p, "rb").read() for p in sys.argv[2:5])
# the image builders from test_discs.py (only their functions)
src = open(os.path.join(HERE, "tests", "test_discs.py")).read()
ns = {"discs": discs, "struct": struct, "S": 2048, "rnd": random.Random(1)}
for node in ast.parse(src).body:
    if isinstance(node, ast.FunctionDef) and node.name in ("blob", "xiso", "make_xbox", "gcm", "iso", "flat"):
        exec(compile(ast.Module([node], []), "test_discs", "exec"), ns)
tmp = tempfile.mkdtemp()
s64 = [open(os.path.join(HERE, "..", "schedules", "64", n), "rb").read() for n in SC.SEASON_FILES]
s162 = G.seasons(G.default_options(), 7)
A = "/tmp/rtk/MVP-Roster-Toolkit-Native/source/assets/"
PROG, ROOK, RES = (open(A + n, "rb").read() for n in ("progress.big", "rookie.big", "resign.csv"))
opts = dict(chemistry=150, closers=30, energy_use=150, energy_tired=45, injury_length=80, injury_season=True, pt_hitters=(4.0, 3.0, 2.0, 1.0),
            pt_pitchers=[2] * 36, dev_speed=150, aging=50, retirement=80, rookie_quality=2, rookie_pitches=True, resign_chance=110,
            schedule=s64, goals=True, tuning=[("batterai", "PitchLoc", "60.0"), ("stealtune", "nope", "1")], five_man=True, rest_max=4, cpu_rest_fix=True, trainer=85, budget_growth=30,
            energy_recovery=20)


# league balance: over 100 the pitchers' table goes up more and down less, the hitters' the other way; 100 changes nothing
_f = CP.dynasty_files({"dev_balance": 120}, lambda q: PROG, lambda q: q == CP.PROGRESS)
_new = {n.lower(): SC.unpacked(d).decode("latin-1") for n, d in SC.read_big(_f[CP.PROGRESS][0])}
_row = lambda n: [float(z) for z in next(l for l in _new[n].splitlines() if l.startswith("25,3,")).split(",")[2:5]]
assert _row("progbadj.csv")[:2] == [0.48, 0.275] and _row("progpadj.csv")[:2] == [0.72, 0.225], (_row("progbadj.csv"),)
for _s in CP.ROOKIE_SHARES.values():
    assert abs(sum(_s) - 1) < 1e-9
_f = CP.dynasty_files({"rookie_quality": 1}, lambda q: ROOK, lambda q: q == CP.ROOKIE)
_star = SC.unpacked({n.lower(): d for n, d in SC.read_big(_f[CP.ROOKIE][0])}["star.csv"]).decode("latin-1")
assert "SP,0.05,0.51,0.285,0.13,0.05,0.025" in _star, _star
assert not CP.dynasty_files({"dev_balance": 100}, lambda q: PROG, lambda q: True)


def games_on(big):
    have = dict(SC.read_big(big))
    return [set(SC.games_per_team(SC.unpacked(have[n])).values()) for n in SC.SEASON_FILES]


def xbe_at(xbe, va, n):
    o = CP.xbe_offset(xbe, va)
    return xbe[o:o + n]


def check_xbe(x):
    assert xbe_at(x, 0x19D1A3, 4) == struct.pack("<I", 64)
    assert xbe_at(x, 0x1D050F, 1) == b"\x04"
    assert xbe_at(x, 0x49CA02, 9)[:5] == b"\x6a\x01\x6a\x01\xe8"  # rookies: star.csv drawn
    assert xbe_at(x, 0x449786, 5) == b"\x6a\x04\x58\x5e\xc3" and xbe_at(x, 0x44976B, 3) == b"\x0f\x95\xc2"
    assert xbe_at(x, 0x1A72D6, 1) == b"\x90" and xbe_at(x, 0x1A72DC, 2) == b"\x90\x90"
    assert xbe_at(x, 0x1C6EA2, 3) == bytes([0x6A, 15, 0x58]) and xbe_at(x, 0x1C6E8F, 1) == b"\xeb"
    assert xbe_at(x, 0x636004, 4) == struct.pack("<I", 30)
    assert struct.unpack("<f", xbe_at(x, 0x5B8C30, 4))[0] == 192.0
    assert struct.unpack("<f", xbe_at(x, CP.XBOX_CAVE[1], 4))[0] == 20.0
    assert xbe_at(x, 0x4609B8, 4) == struct.pack("<I", CP.XBOX_CAVE[1])
    assert struct.unpack("<f", xbe_at(x, CP.XBOX_CAVE[0], 4))[0] == -0.075 or abs(
        struct.unpack("<f", xbe_at(x, CP.XBOX_CAVE[0], 4))[0] + 0.075) < 1e-6
    import consolepatch as C2
    t = struct.unpack("<18i", xbe_at(x, C2.XBOX_DEAD, 72))
    assert t[:9] == (10, 7, 5, 3, 2, 1, 1, 0, 0) or t[:9][0] == 10, t  # (tired below 45)
    assert xbe_at(x, 0x1CC515, 1) == bytes([45]) and xbe_at(x, 0x1CC52C, 4) == struct.pack("<I", C2.XBOX_DEAD)
    assert xbe_at(x, 0x1CC63D, 4) == struct.pack("<I", C2.XBOX_DEAD + 36)
    days = struct.unpack("<200I", xbe_at(x, 0x62D480, 800))
    assert days[25] == round(40 * 0.8 * 64 / 162) and days[125] == round(255 * 0.8 * 64 / 162), days[:30]
    assert struct.unpack("<4f", xbe_at(x, 0x5AF164, 16)) == (4.0, 3.0, 2.0, 1.0) and xbe_at(x, 0x5AF174, 36) == bytes([2] * 36)
    assert abs(struct.unpack("<f", xbe_at(x, CP.XBOX_CAVE[2], 4))[0] - 3.0) < 1e-6
    assert xbe_at(x, 0x1B48C7, 4) == struct.pack("<I", C2.XBOX_DEAD + 72) and abs(struct.unpack(
        "<f", xbe_at(x, C2.XBOX_DEAD + 72, 4))[0] - 0.15) < 1e-6
    assert xbe_at(x, 0x45FB52, 4) == struct.pack("<I", C2.XBOX_DEAD + 76)
    # everything else in the program as it was
    diff = sum(a != b for a, b in zip(x, XBE))
    assert len(x) == len(XBE) and diff <= 1100, diff


# ---- Xbox image (an xiso and a Redump-style one)
tree = {"default.xbe": XBE, "data": {"database": {"schedule.big": BIG, "progress.big": PROG, "rookie.big": ROOK,
                                                  "resign.csv": RES}, "datafile": {"datafile.big": DFILE},
                                     "other": {"a.bin": ns["blob"](5000)}}}
# a mod (the Mods tab's layout): one file the disc has, made bigger, and one it doesn't
groot = os.path.join(tmp, "game")
MOD_A = ns["blob"](9000)
os.makedirs(os.path.join(groot, "mods", "Test", "data", "other"))
open(os.path.join(groot, "mods", "Test", "data", "other", "a.bin"), "wb").write(MOD_A)
open(os.path.join(groot, "mods", "Test", "data", "other", "new.bin"), "wb").write(b"x")
open(os.path.join(groot, "mods", "mods.txt"), "w").write("on Test\n")
opts["mods"] = CP.mod_files(groot)
for base in (0, 0x2080000):
    src_img = os.path.join(tmp, f"x{base}.iso")
    open(src_img, "wb").write(ns["make_xbox"](tree, base))
    before = open(src_img, "rb").read()
    out = os.path.join(tmp, f"x{base}-patched.iso")
    done = CP.patch(src_img, out, opts)
    assert open(src_img, "rb").read() == before, "the original changed"
    rec = CP.read_record(out)
    assert rec and rec["platform"] == "xbox" and rec["games"] == 64 and not CP.read_record(src_img), rec
    assert any("(1 of 2 numbers found)" in x for x in done) and any("mod Test" in x for x in done), done
    with discs.open_xbox(out) as d:
        assert d.read("data/other/a.bin") == MOD_A
        import tuning05 as T5
        big = dict(SC.read_big(d.read(CP.DATAFILE)))
        txt = SC.unpacked([v for k, v in big.items() if k.lower() == "datafile.txt"][0]).decode("latin-1")
        assert T5.parse(txt)["batterai"]["PitchLoc"] == "60.0"
        assert d.read("data/database/resign.csv") != RES and d.read("data/database/progress.big") != PROG
        assert d.read("data/database/rookie.big") != ROOK
        check_xbe(d.read("default.xbe"))
        assert games_on(d.read(CP.SCHEDULE)) == [{64}] * 3
        assert d.read(CP.DATAFILE) != DFILE
    print("xbox image ok at", hex(base), "-", len(done), "changes")
info = CP.make_patch(src_img, out, out + ".xdelta")  # a patch file of the patched disc, applied to the original
assert info["mvp05plus"]["games"] == 64 and CP.patch_info(out + ".xdelta")["original_crc32"] == info["original_crc32"]
CP.apply_patch(src_img, out + ".xdelta", out + ".applied")
assert open(out + ".applied", "rb").read() == open(out, "rb").read()
print("patch file:", os.path.getsize(out + ".xdelta"), "bytes for a", os.path.getsize(out), "byte disc")
try:
    CP.apply_patch(out, out + ".xdelta", out + ".wrong")  # the wrong disc: refused
    raise AssertionError("applying to the wrong disc should fail")
except CP.PatchError as e:
    print("wrong disc:", str(e)[:70])
try:
    CP.patch(out, out + "2", opts)  # a patched disc again: refused (its goals would be sized twice)
    raise AssertionError("a re-patch should be refused")
except CP.PatchError as e:
    assert not os.path.exists(out + "2") and not os.path.exists(out + "2.part")
    print("patched before:", str(e)[:80])
open(src_img, "wb").write(before)
before_x = open(src_img, "rb").read()
bad = bytearray(XBE); o = CP.xbe_offset(XBE, 0x1D050F); bad[o] = 7  # a different build: refused
tree2 = dict(tree, **{"default.xbe": bytes(bad)})
open(src_img, "wb").write(ns["make_xbox"](tree2, 0))
try:
    CP.patch(src_img, out + "3", opts)
    raise AssertionError("a different program should be refused")
except CP.PatchError as e:
    print("other build:", str(e)[:80])

# ---- Xbox folder: in place, again, and put back
fold = os.path.join(tmp, "xf")
for p, v in ns["flat"](tree):
    os.makedirs(os.path.dirname(os.path.join(fold, p)), exist_ok=True)
    open(os.path.join(fold, p), "wb").write(v)
CP.patch(fold, None, opts)
check_xbe(open(os.path.join(fold, "default.xbe"), "rb").read())
CP.patch(fold, None, dict(opts, rest_max=6))  # again: from the originals
x = open(os.path.join(fold, "default.xbe"), "rb").read()
assert xbe_at(x, 0x1D050F, 1) == b"\x06"
CP.patch(fold, None, dict(schedule=s162))  # just a schedule: last time's program changes undone
x = open(os.path.join(fold, "default.xbe"), "rb").read()
assert x == XBE and games_on(open(os.path.join(fold, CP.SCHEDULE), "rb").read()) == [{162}] * 3
back = CP.restore_folder(fold)
assert open(os.path.join(fold, CP.SCHEDULE), "rb").read() == BIG, back
print("xbox folder ok")

# ---- GameCube: the real Start.dol (argument 5), every option
import gciso
DOL = open(sys.argv[5], "rb").read()
gtree = {"Start.dol": DOL, "data": {"database": {"schedule.big": BIG, "progress.big": PROG, "rookie.big": ROOK,
                                                 "resign.csv": RES}, "datafile": {"datafile.big": DFILE}}}
img = bytearray(ns["gcm"](gtree, b"GV4E69"))
gpath = os.path.join(tmp, "g.iso")
open(gpath, "wb").write(img)
with discs.open_gamecube(gpath) as d:
    dol_at = d.files()["start.dol"][0]
struct.pack_into(">I", img, 0x420, dol_at)  # (the disc header's executable: where the FST put Start.dol)
open(gpath, "wb").write(img)
out = os.path.join(tmp, "g-patched.iso")
done = CP.patch(gpath, out, dict(opts, mods=None))
head = DOL[:0x100]
with discs.open_gamecube(out) as d:
    assert games_on(d.read(CP.SCHEDULE)) == [{64}] * 3
    nd = d.read("start.dol")

    def gw(a):
        return struct.unpack_from(">I", nd, gciso._file_offset(head, a))[0]
    assert gw(gciso.SEASON_AT) == gciso.LI_R3 | 64 and gw(0x8009CC94) == 0x28000003 and gw(0x800A5384) == 0x38600055
    assert gw(0x80622B80) == 30 and gw(0x8061D820 + 4 * 25) == round(40 * 0.8 * 64 / 162)
    assert d.read("data/database/resign.csv") != RES
    diff = sum(x != y for x, y in zip(nd, DOL))
    assert len(nd) == len(DOL) and diff < 1200, diff
print("gamecube ok -", len(done), "changes")

# ---- PS2: the real SLUS_211.35 (argument 6), every option
ELF = open(sys.argv[6], "rb").read()
ptree = {"SYSTEM.CNF": b"BOOT2 = cdrom0:\\SLUS_211.35;1\r\n", "SLUS_211.35": ELF,
         "DATA": {"DATABASE": {"SCHEDULE.BIG": BIG, "PROGRESS.BIG": PROG, "ROOKIE.BIG": ROOK, "RESIGN.CSV": RES},
                  "DATAFILE": {"DATAFILE.BIG": DFILE}}}
ppath = os.path.join(tmp, "p.iso")
open(ppath, "wb").write(ns["iso"](ptree))
out = os.path.join(tmp, "p-patched.iso")
done = CP.patch(ppath, out, dict(opts, mods=None))
with discs.open_ps2(out) as d:
    assert games_on(d.read(CP.SCHEDULE)) == [{64}] * 3
    ne = d.read("slus_211.35")

    def pw(a):
        return struct.unpack_from("<I", ne, a - 0x100000 + 0x1000)[0]
    assert pw(CP.PS2_SEASON) == 0x24020040 and pw(0x1AF148) == 0x2C420004 and pw(0x7E0C00) == 30
    assert pw(0x7DB540 + 4 * 25) == round(40 * 0.8 * 64 / 162)
    diff = sum(x != y for x, y in zip(ne, ELF))
    assert len(ne) == len(ELF) and diff < 1200, diff
try:
    CP.patch(out, out + "2", opts)
    raise AssertionError("a patched PS2 disc should be refused")
except CP.PatchError:
    pass
print("ps2 ok -", len(done), "changes")
shutil.rmtree(tmp, ignore_errors=True)
print("console patcher tests passed")
