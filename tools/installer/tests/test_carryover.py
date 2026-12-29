"""Bring it over: everything Plus keeps for the player comes along, copied or moved, and nothing of the program's.
usage: python3 tests/test_carryover.py   (from tools/installer)"""
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..")]
import carryover  # noqa: E402
import discs  # noqa: E402
import settings as ST  # noqa: E402
import updater  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
shipped = open(os.path.join(REPO, ST.FILE), encoding="utf-8").read()
MINE = ["assets/default.xbe", "assets/data/a.big", "hdd/TDATA/s/save.dat", "save backups/b/x", "save library/l/x",
        "league news/n.json", "mods/mods.txt", "mods/Mod A/data/a.big", "music/music.json", "music/s.asf",
        "gc_icons/data/i.big", "ps2_icons/data/i.big", "gamecube/datafile.big", "ps2/datafile.big",
        "schedules/imported/imported.json", "schedules/original/schedule.big", "schedules/current.json",
        "console patcher/c.json", "screenshots/1.png", "mvp05-plus-launcher.json"]
PROGRAM = ["MVP05.exe", "RELEASE-NOTES.md", "schedules/schedules.json", "tweaks/data/x.big", "logs/a.log"]


def put(root, name, text="x"):
    p = os.path.join(root, *name.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


discs.xbe_title = lambda data: (discs.XBOX_TITLE, "MVP Baseball 2005")
for move in (False, True):
    with tempfile.TemporaryDirectory() as old, tempfile.TemporaryDirectory() as new:
        for n in MINE + PROGRAM:
            put(old, n, "old " + n)
        put(old, ST.FILE, shipped)
        ST.write(old, {"width": 1280, "height": 720, "console_lighting": 1, "unlock_all": True})
        put(new, ST.FILE, shipped)
        put(new, "MVP05.exe", "new")
        put(new, "mvp05-plus-launcher.json", json.dumps({"offered_bring_over": True}))
        n = carryover.bring_over(old, new, move, say=lambda t: None)
        assert n == len(MINE), (n, len(MINE))
        for f in MINE:
            assert open(os.path.join(new, *f.split("/"))).read() == "old " + f, f
            assert os.path.exists(os.path.join(old, *f.split("/"))) != move, f
        assert open(os.path.join(new, "MVP05.exe")).read() == "new"
        assert not any(os.path.exists(os.path.join(new, *f.split("/"))) for f in PROGRAM[1:])
        s = ST.read(new)
        assert (s["width"], s["console_lighting"], s["unlock_all"]) == (1280, 1, True), s
# an update never writes any of it
for f in MINE:
    assert not updater._safe(f) or f in ("mvp05-plus-launcher.json",), f
# and every folder of the player's named in the code is on the list
names = set()
for d in ("installer", "saves", "audio"):
    for f in os.listdir(os.path.join(REPO, "tools", d)):
        if f.endswith(".py"):
            names |= set(re.findall(r'os\.path\.join\(root, "([a-z][a-z ]+)"', open(os.path.join(REPO, "tools", d, f),
                                                                                   encoding="utf-8").read()))
left = names - {c.split("/")[0] for c in carryover.CARRY} - {"memory dumps", "logs"}
assert not left, f"kept beside the game but not brought over: {left}"
print("bring it over: all good")
