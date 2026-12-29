"""What the Launcher says after the game quits: python tests/test_quits.py"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import quits as Q  # noqa: E402

GAME = "MVP05" if os.path.isfile(os.path.join(os.path.dirname(Q.__file__), "consolepatch.py")) else "MVP06"
now = time.time()


def case(code, seconds, log=None, dump=False, old=False):
    root = tempfile.mkdtemp()
    if log is not None:
        os.makedirs(os.path.join(root, "logs"))
        p = os.path.join(root, "logs", GAME.lower() + "_007.log")
        with open(p, "w") as f:
            f.write(log)
        if old:
            os.utime(p, (now - 900, now - 900))
    if dump:
        os.makedirs(os.path.join(root, "CrashDumps"))
        open(os.path.join(root, "CrashDumps", GAME + ".2026.dmp"), "w").close()
    return Q.after(root, GAME, code, seconds, now)


END = "[    1.0] [info] [t1] booted\n[   99.0] [info] [t1] Exit (0)\n"
assert case(0, 3600, END) is None                                  # a normal evening
assert "closed after 4 seconds" in case(0, 4, END)[0]              # a quick quit: said, in case it wasn't the player
assert "closed after 1 second." in case(0, 0.4, END)[0]
w, log = case(0xC0000005, 3, "[ 1.0] booted\n")
assert "stopped as soon as it opened" in w and log.endswith("_007.log")
assert "unexpectedly" in case(0xC0000005 - 2**32, 2400, "[ 1.0] booted\n")[0]  # (a signed code)
assert "unexpectedly" in case(0, 2400, END, dump=True)[0]          # after a title relaunch only the dump tells
assert case(0, 2400, "[ 1.0] booted\n") is None                    # carried on in another copy
w, log = case(0xC0000135, 0.2)
assert "didn't open" in w and "can't find a file" in w and log is None
w, log = case(1, 0.2, END, old=True)                               # an old log isn't this run's
assert "didn't open" in w and log is None
assert "is missing" in Q.started_badly(OSError(2, "x"), "/nowhere/" + GAME + ".exe")
e = OSError(13, "x")
e.winerror = 225
assert "antivirus" in Q.started_badly(e, __file__)
print("quits: all good")
