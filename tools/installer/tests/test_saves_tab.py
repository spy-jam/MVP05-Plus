"""Saves tab: five of a kind, copies and renames with their League News and earlier backups, restores undone when they
fail, leftovers not listed, activating with too many active, exporting a save that isn't active.
python tests/test_saves_tab.py <a dynasty's folder>"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "..", "saves")]
import backups as B  # noqa: E402
import editor05 as E  # noqa: E402
import news05 as N  # noqa: E402
import saves05 as S  # noqa: E402

src = sys.argv[1]
root = tempfile.mkdtemp()
data = open(os.path.join(src, "data.dat"), "rb").read()
first = S.new_save(root, src, data, "FIRST")
assert [s["name"] for s in S.list_saves(root)] == ["FIRST"] and S.kind_of(first) == "Dynasty"


def raises(kind, f, *a):
    try:
        f(*a)
    except kind as e:
        return e
    raise AssertionError(f"{f.__name__} should have been refused")


# League News' record and a backup, then a rename: both still found, and the save's data the same but its name
save = N.read_save(open(os.path.join(first, "data.dat"), "rb").read())
led = N.read_ledger(root, save)
led["honors"] = [{"kind": "test"}]
os.makedirs(os.path.dirname(led["path"]), exist_ok=True)
N._write_ledger(led)
os.makedirs(os.path.join(root, "league news", "FIRST"))
open(os.path.join(root, "league news", "FIRST", "2008-04-01.html"), "w").write("x")
S.backup_folder(root, first, "a test")
second = S.rename_save(root, first, "SECOND")
assert not os.path.exists(first) and [s["name"] for s in S.list_saves(root)] == ["SECOND"]
new = N.read_save(open(os.path.join(second, "data.dat"), "rb").read())
assert N.read_ledger(root, new)["honors"] == [{"kind": "test"}]
assert os.path.isfile(os.path.join(root, "league news", "SECOND", "2008-04-01.html"))
assert len(E.earlier_copies(root, second)) == 2  # (the test's and the rename's, under the old name)
assert N.with_backups(root, new)["from_backups"] == 2
assert E.Editor(second).x == E.Editor(src).x
raises(S.SaveError, S.rename_save, root, second, "SECOND")
# renamed again: the backups of both earlier names
third = S.rename_save(root, second, "THIRD")
assert len(E.earlier_copies(root, third)) == 3
# four at most in the game: a fifth copy goes to the library, whatever's there already
for n in ("C1", "C2", "C3"):
    assert os.path.dirname(S.copy_save(root, third, n)) == S.udata(root)
c4 = S.copy_save(root, third, "C4")
assert os.path.dirname(c4) == S.library(root) and len(S.in_game(root, "Dynasty")) == 4
c42 = S.copy_save(root, third, "C4")
assert c42 != c4 and len(S.list_library(root)) == 2
full = raises(S.SlotsFull, S.bring_back, root, c4)
assert len(full.saves) == 4
away, back = S.swap(root, third, c4)
assert os.path.dirname(away) == S.library(root) and S.name_of(back) == "C4" and len(S.in_game(root, "Dynasty")) == 4
taken = [s for s in S.list_library(root) if s["name"] == "C4"][0]["folder"]
S.delete_save(root, S.in_game(root, "Dynasty")[-1]["folder"])
raises(S.NameTaken, S.bring_back, root, taken)
assert S.name_of(S.bring_back(root, taken, "C5")) == "C5"
# a restore: only the saves in it; undone when it can't be finished; its leftovers no saves
b = next(x for x in B.list_backups(root) if x["name"].endswith("before deleting"))
gone = b["items"][0]["id"]
assert gone not in B.save_folders(os.path.join(root, "hdd"))
B.restore(root, b["path"], say=lambda t: None)
B.restore(root, b["path"], say=lambda t: None)  # (twice in the same second)
assert gone in B.save_folders(os.path.join(root, "hdd")) and len(S.in_game(root, "Dynasty")) == 5
dat = os.path.join(S.udata(root), gone, "data.dat")
open(dat, "ab").write(b"mine")
real = os.replace


def broken(a, b_):
    if a.endswith(".restoring"):
        raise OSError("in use")
    return real(a, b_)


B.os.replace = broken
try:
    raises(OSError, B.restore, root, b["path"], lambda t: None)
finally:
    B.os.replace = real
assert open(dat, "rb").read().endswith(b"mine"), "the save there before should be back"
for tail in S.CUT_SHORT:
    shutil.copytree(os.path.join(S.udata(root), gone), os.path.join(S.udata(root), gone + tail))
assert len(S.list_saves(root)) == 5 and len(B.save_folders(os.path.join(root, "hdd"))) == 5
print("saves tab tests passed")
