"""tools/installer/windups06.py with made-up files, and the places that share its numbers (nothing of EA's in here)."""
import os
import re
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..", "..", "..")
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(REPO, "tools", "saves"), os.path.join(REPO, "tools", "saves", "mvp05", "lib")]

import discs  # noqa: E402
import draft05 as D  # noqa: E402
import editor05 as E  # noqa: E402
import mods  # noqa: E402
import windups06 as W  # noqa: E402

# archives there and back
files = [("a.txt", b"hello"), ("SIGP0000.ord", bytes(33)), ("empty", b"")]
assert W.read_big(W.write_big(files)) == files

# the Save Editor's names: 06's in the list only with the mod on, and each name's number found again
assert E.OWN["delivery"] == W.FIRST and len(E.NAMED["delivery"]) == W.FIRST + W.COUNT
assert sorted(E.ORDER06) == list(range(W.COUNT)) and len(set(E.NAMED["delivery"])) == len(E.NAMED["delivery"])
assert len(E.named_list("delivery")) == W.FIRST and "06 Sidearm 4" not in E.named_list("delivery")
E.mod06 = lambda: True
assert len(E.named_list("delivery")) == W.FIRST + W.COUNT and len(E.named_list("stance")) == E.OWN["stance"]
assert E.named_value("delivery", "06 Sidearm 4") == 74 and E.named("delivery", 74) == "06 Sidearm 4"

# the game's own table of the nearest ones is the draft class's
with open(os.path.join(REPO, "src", "game", "deliveries.cpp"), encoding="utf-8") as f:
    near = re.search(r"kNearest\[\] = \{([^}]*)\}", f.read())[1]
assert [int(x) for x in near.split(",")] == D._DELIVERY and len(D._DELIVERY) == W.COUNT

# whether it's on
with tempfile.TemporaryDirectory() as root:
    assert not W.installed(root)
    for rel in (W.ANIMS, W.DATAFILE):
        p = os.path.join(mods.mods_dir(root), W.NAME, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").close()
    mods.write_list(root, [(W.NAME, True)])
    assert W.installed(root)
    mods.write_list(root, [(W.NAME, False)])
    assert not W.installed(root)

# an MVP06-Plus found beside this one, or named
with tempfile.TemporaryDirectory() as top:
    here, there = os.path.join(top, "MVP05-Plus"), os.path.join(top, "MVP06-Plus", "assets")
    os.makedirs(here)
    os.makedirs(there)
    assert W.find06(here) is None
    with open(os.path.join(there, "default.xbe"), "wb") as f:
        f.write(b"x")
    title, discs.xbe_title = discs.xbe_title, lambda data: (W.TITLE06, "MVP 06")
    assert os.path.realpath(W.find06(here)) == os.path.realpath(there)
    assert os.path.realpath(W.find06(top + "/none", os.path.dirname(there))) == os.path.realpath(there)
    discs.xbe_title = title
    try:
        W.files(here, there)
    except W.WindupError as e:
        assert "anims.big" in str(e)
    else:
        raise AssertionError("made from nothing")
print("MVP 06 deliveries: all good")
