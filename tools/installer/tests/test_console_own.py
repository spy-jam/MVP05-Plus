"""Settings edited for the console copy alone (the Console Patcher's Edit buttons): they start as MVP05-Plus's, only
hold what a console takes, never change MVP05-Plus's files, and go back.
python tests/test_console_own.py"""
import os
import shutil
import sys
import tempfile
from unittest.mock import MagicMock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "..", "saves")]
for n in ("tkinter", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox", "tkinter.font"):
    sys.modules[n] = MagicMock()
import consolepatch as CP  # noqa: E402
import install as I  # noqa: E402
import mods as M  # noqa: E402
import news05 as N  # noqa: E402
import settings as ST  # noqa: E402

root = tempfile.mkdtemp()
shutil.copy(os.path.join(HERE, "..", "..", "..", ST.FILE), root)
for m in ("Alpha", "Beta"):
    os.makedirs(os.path.join(root, "mods", m, "data", "other"))
    with open(os.path.join(root, "mods", m, "data", "other", m + ".big"), "wb") as f:
        f.write(b"x")
M.write_list(root, [("Alpha", True), ("Beta", False)])
ST.write(root, dict(pitcher_recovery=75, cpu_rest=3, energy_use=150, blown_calls=6))
files = [os.path.join(root, ST.FILE), os.path.join(root, "mods", "mods.txt")]
before = [open(p, "rb").read() for p in files]
assert set(I.PT_CUSTOM_KEYS) == set(N.PT_CUSTOM_HIT) | set(N.PT_CUSTOM_PIT)
d = os.path.join(root, I.CONSOLE_FOLDER)
os.makedirs(d)
for g in ("Dynasty", "Gameplay"):
    st, own = I.console_settings(root, g)
    assert not own and st == ST.read(root), g
    ST.write(d, I.console_start(root, g))
st, own = I.console_settings(root, "Dynasty")
assert own and st["energy_use"] == 150 and st["pitcher_recovery"] == 100 and st["cpu_rest"] == 0, st  # (75% and Never
# don't work on a console)
assert not st["award_full_season"] and "contract_prices" not in st and "blown_calls" not in st, st
ST.write(d, {"blown_calls": 20})
assert I.console_settings(root, "Gameplay")[0]["blown_calls"] == 20 and ST.read(root)["blown_calls"] == 6
I.console_forget(root, "Gameplay")
assert not I.console_settings(root, "Gameplay")[1] and I.console_settings(root, "Dynasty")[1], "only that group's"
I.console_forget(root, "Dynasty")
assert not I.console_settings(root, "Dynasty")[1]
names = lambda: {m for _f, m in CP.mod_files(root, I.console_mods(root)).values()}
assert names() == {"Alpha"}
I.console_mods(root, ["Beta"])
assert names() == {"Beta"} and {m for _f, m in CP.mod_files(root).values()} == {"Alpha"}
I.console_mods(root, [])
assert names() == set()
I.console_mods(root, False)
assert names() == {"Alpha"}
assert [open(p, "rb").read() for p in files] == before, "MVP05-Plus's own files changed"
shutil.rmtree(root)
print("console copy settings tests passed")
