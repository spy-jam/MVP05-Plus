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
kinds = (("delivery", W.FIRST, W.COUNT, "06 Sidearm 4"), ("stance", W.FIRST_STANCE, W.STANCES, "06 Open 12"))
for kind, first, count, one in kinds:
    assert E.OWN[kind] == first and len(E.NAMED[kind]) == first + count <= 128
    assert sorted(E.ORDER06[kind]) == list(range(count)) and len(set(E.NAMED[kind])) == len(E.NAMED[kind])
    assert len(E.named_list(kind)) == first and one not in E.named_list(kind)
E.mod06 = lambda field: True
for kind, first, count, one in kinds:
    assert len(E.named_list(kind)) == first + count and one in E.named_list(kind)
assert E.named_value("stance", "06 Open 12") == 100 and E.named_list("stance")[66:68] == ["06 Normal 1", "06 Normal 2"]
assert E.named_value("delivery", "06 Sidearm 4") == 74 and E.named("delivery", 74) == "06 Sidearm 4"

# the game's own table of the nearest ones is the draft class's
with open(os.path.join(REPO, "src", "game", "deliveries.cpp"), encoding="utf-8") as f:
    code = f.read()
for name, table, count in (("kNearest", D._DELIVERY, W.COUNT), ("kNearestStance", D._STANCE, W.STANCES)):
    near = re.search(name + r"\[\] = \{([^}]*)\}", code)[1]
    assert [int(x) for x in near.split(",")] == table and len(table) == count

# the rookies' (rookie_06): every delivery and stance of theirs is in one group, and it's MVP05-Plus's alone
with open(os.path.join(REPO, "src", "game", "hooks.cpp"), encoding="utf-8") as f:
    code = f.read()
code = code[code.index("void Rookies06"):code.index("void DraftClassIn")]
groups = {n: [int(x) for x in re.search(n + r"\[\] = \{([^}]*)\}", code)[1].split(",")]
          for n in ("kOverhand", "kThreeQuarter", "kSidearm", "kSubmarine")}
assert sorted(sum(groups.values(), [26])) == list(range(W.COUNT))
for n, word in (("kOverhand", "Overhand"), ("kThreeQuarter", "3/4"), ("kSidearm", "Sidearm"), ("kSubmarine", "Sub")):
    assert all(word in E.NAMED["delivery"][W.FIRST + i] for i in groups[n]), n
    assert f"{n}[under({len(groups[n])})]" in code
starts = [int(x) for x in re.search(r"kStances\[4\] = \{([^}]*)\}", code)[1].split(",")]
assert sorted(starts) == [0, 9, 18, 27] and [D._STANCE[s] for s in starts] == [0, 1, 2, 3]

# whether it's on
with tempfile.TemporaryDirectory() as root:
    assert not W.installed(root)
    for rel in (W.ANIMS, W.DATAFILE):
        p = os.path.join(mods.mods_dir(root), W.NAME, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").close()
    mods.write_list(root, [(W.NAME, True)])
    assert W.installed(root) and not W.installed(root, "stance")  # (made before it had the stances)
    with open(os.path.join(mods.mods_dir(root), W.NAME, *W.ANIMS.split("/")), "wb") as f:
        f.write(W.write_big([("SIGB0066.ord", b"x")]))
    assert W.installed(root, "stance")
    mods.write_list(root, [(W.NAME, False)])
    assert not W.installed(root) and not W.installed(root, "stance")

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
print("MVP 06 content: all good")
