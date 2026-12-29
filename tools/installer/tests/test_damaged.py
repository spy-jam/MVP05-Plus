"""Damaged and odd files: none of them may stop the Launcher or write outside its own folders.
python tests/test_damaged.py"""
import os
import shutil
import struct
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "..", "audio")]
import audiodec  # noqa: E402
import backups as B  # noqa: E402
import carryover as C  # noqa: E402
import discs  # noqa: E402
import loc  # noqa: E402
import mods as M  # noqa: E402
import settings as ST  # noqa: E402

top = tempfile.mkdtemp()


def put(root, rel, data=b"x"):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


# the settings file, saved by whatever editor
root = os.path.join(top, "settings")
for text, want in (('﻿width = 5\n'.encode(), 5), ("width = 5\n".encode("utf-16"), 5), (b"# caf\xe9\nwidth = 5\n", 5),
                   (b'display_mode = "full\nwidth = 5\n', 5), (b"width = 0.5\n", 0.5), (b"width = 5\nwidth = 5\n", 5)):
    p = put(root, ST.FILE, text)
    assert ST.read(root)["width"] == want, text
    ST.write(root, {"width": 7})
    with open(p, encoding="utf-8") as f:
        now = f.read()
    assert ST.read(root)["width"] == 7 and now.count("\nwidth = ") + now.startswith("width = ") == 1, now

# a mod's zip with a path that leaves its folder, and names Windows can't have
root = os.path.join(top, "mods")
for rel in ("assets/default.xbe", "assets/data/stadium/fenwday.big"):
    put(root, rel)
z = os.path.join(root, "Pack.zip")
with zipfile.ZipFile(z, "w") as f:
    for n in ("data/../../../out.txt", "data/stadium/a:b.big", "v1./data/stadium/fenwday.big", "data/stadium/new.big"):
        f.writestr(n, "x")
src = M.from_zip(z)
name, n = M.install(root, src, M.plan(M.Assets(root), src), {})
src.close()
assert n == 2 and M.mod_files(root, name) == ["data/stadium/fenwday.big", "data/stadium/new.big"]
assert not os.path.exists(os.path.join(root, "out.txt"))
old = os.path.join(M.mods_dir(root), name, "data", "stadium", "new.big")
os.utime(old, (0, 0))  # (1970: a zip can't hold it)
assert M.export_zip(root, name, os.path.join(root, "out.zip")) == 2
put(root, "mods/mods.txt", b"on Caf\xe9\non " + name.encode() + b"\n")
assert M.read_list(root) == [(name, True)]
os.chmod(old, 0o444)
M.remove(root, name)
assert M.read_list(root) == []

# a save's name cut short
tid = B.TITLE_UDATA.replace(os.sep, "/")
put(root, f"save backups/2026-01-01 00-00-00/{tid}/A/SaveMeta.xbx", b"\xff\xfeN\0a\0m\0e\0=\0A")
put(root, f"save backups/2026-01-01 00-00-00/{B.LIST}")
assert len(B.list_backups(root)) == 1

# the game's text, not whole
for bad in (b"", b"LOCL", b"LOCL" + struct.pack("<IIII", 60, 0, 1, 20) + "ab".encode("utf-16le")):
    try:
        loc.read(bad)
        raise AssertionError("read")
    except ValueError:
        pass

# a song's names after a big picture
frame = lambda i, b: i + struct.pack(">I", len(b)) + b"\0\0" + b
body = frame(b"APIC", bytes(2 << 20)) + frame(b"TIT2", b"\3Song")
size = bytes((len(body) >> s) & 127 for s in (21, 14, 7, 0))
assert audiodec.tags(put(root, "x.mp3", b"ID3\3\0\0" + size + body))["title"] == "Song"

# an older install brought over, stopped partway, then again
xbe = bytearray(0x400)
xbe[:4] = b"XBEH"
struct.pack_into("<I", xbe, 0x104, 0x10000)
struct.pack_into("<I", xbe, 0x118, 0x10180)
struct.pack_into("<I", xbe, 0x188, discs.XBOX_TITLE)
for move in (False, True):
    a, b = (os.path.join(top, f"{w}{move}") for w in ("old", "new"))
    os.makedirs(b)
    files = {"assets/default.xbe": bytes(xbe), "assets/data/a.big": b"1", "hdd/E/s.dat": b"2", "mods/m.txt": b"3"}
    for rel, data in files.items():
        put(a, rel, data)
    what = "move" if move else "copy2"
    real, count = getattr(shutil, what), [0]

    def full(*x, **k):
        count[0] += 1
        if count[0] == 3:
            raise OSError(28, "No space left on device")
        return real(*x, **k)
    setattr(shutil, what, full)
    try:
        C.bring_over(a, b, move, lambda t: None)
        raise AssertionError("it should have stopped")
    except OSError:
        pass
    setattr(shutil, what, real)
    C.bring_over(a, b, move, lambda t: None)
    for rel, data in files.items():
        with open(os.path.join(b, *rel.split("/")), "rb") as f:
            assert f.read() == data
shutil.rmtree(top)
print("damaged files: all good")
