"""The Gameplay Adjustments: the Console Patcher's changes (tools/saves/tuning05.py) and the game's
(src/common/gameplay_tuning.h, compiled here when there's a C++ compiler) are the same at every spot of every bar, and
every number changed is in the game's datafile.txt with the value the settings call the default.
python tests/test_gameplay_tuning.py <repo> <datafile.big>"""
import os
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import MagicMock

REPO = os.path.abspath(sys.argv[1])
sys.path[:0] = [os.path.join(REPO, "tools", "installer"), os.path.join(REPO, "tools", "saves")]
for n in ("tkinter", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox", "tkinter.font"):
    sys.modules[n] = MagicMock()
import consolepatch as CP  # noqa: E402
import install  # noqa: E402
import schedules as S  # noqa: E402
import tuning05 as T  # noqa: E402

KEYS = list(T.GAMEPLAY_DEFAULTS)
every = {it[0]: it[3] for it in install.TWEAKS["Gameplay"]}
bars = {k: b for k, b in every.items() if k not in install.PLUS_ONLY}  # (repeat_pitches is done in hooks.cpp, not datafile.txt)
assert [it[0] for it in install.console_items("Gameplay")] == list(bars), "a console offered what it can't take"
assert set(bars) == set(KEYS) and all(bars[k].default == d for k, d in T.GAMEPLAY_DEFAULTS.items()), "defaults"
assert sorted(k for _, ks in install.GAMEPLAY_SECTIONS for k in ks) == sorted(every), "a setting on no tab"
assert T.gameplay_edits({}) == [] == T.gameplay_edits(T.GAMEPLAY_DEFAULTS), "the defaults change nothing"
cases = [dict(T.GAMEPLAY_DEFAULTS, **{k: v}) for k, b in bars.items() for v in {*range(b.lo, b.hi + 1, b.step), b.least, b.most}]
cases.append({k: b.hi for k, b in bars.items()})
cases.append({k: b.lo for k, b in bars.items()})

with open(sys.argv[2], "rb") as f:
    big = dict(S.read_big(f.read()))
text = S.unpacked(next(v for k, v in big.items() if k.lower() == "datafile.txt")).decode("latin-1")
recs = T.parse(text)
for f, v in T.PITCH_WAITS.items():
    assert float(recs["pitcher"][f]) == v, f
for r, f, v in (("batterai", "ContQualityMaxMod_ContactAttr4Pitch", 1.15), ("batterai", "BallSpeedMinMod_BatterPower", .85),
                ("batterai", "ContQualityMaxMod_HotColdZone", 1.1), ("blowncall", "HomeProbability", .03),
                ("arguments", "ProbabilityOnCloseCalls", .1), ("pitcher", "LowEnergyInjury", .2)):
    assert float(recs[r][f]) == v, (r, f)
for c in cases:
    ed = T.gameplay_edits(c)
    new, made = CP.edit_tuning(text, ed)
    after = T.parse(new)
    assert made == len(ed) and all(after[r][f] == v for r, f, v in ed), c
    want = {(r, f) for r, f, _ in ed}
    assert all(after[r][f] == v for r in recs for f, v in recs[r].items() if (r, f) not in want), "another number changed"
print(len(cases), "settings: every number found, nothing else changed")

cases += [dict(T.GAMEPLAY_DEFAULTS, **{k: v}) for k, b in bars.items() for v in range(b.least, b.most + 1)]  # (typed)
cxx = shutil.which("g++") or shutil.which("clang++")
if cxx:
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "t.cpp"), "w") as f:
        f.write('#include "common/gameplay_tuning.h"\n#include <iostream>\nint main(){tuning::Gameplay g;'
                'while(std::cin>>g.contact>>g.power>>g.zones>>g.blown_calls>>g.arguments>>g.tired_injuries>>g.pitch_pace){'
                'for(auto&e:tuning::GameplayEdits(g))std::cout<<e.record<<","<<e.field<<","<<e.value<<";";'
                'std::cout<<"\\n";}}\n')
    subprocess.run([cxx, "-std=c++20", "-I" + os.path.join(REPO, "src"), os.path.join(d, "t.cpp"), "-o",
                    os.path.join(d, "t")], check=True)
    got = subprocess.run([os.path.join(d, "t")], input="\n".join(" ".join(str(c[k]) for k in KEYS) for c in cases),
                         capture_output=True, text=True, check=True).stdout.split("\n")
    for c, line in zip(cases, got):
        assert line == "".join(",".join(e) + ";" for e in T.gameplay_edits(c)), (c, line)
    shutil.rmtree(d)
    print("the game's changes are the same")
print("gameplay tuning tests passed")
