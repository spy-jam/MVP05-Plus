"""The adjustments' sliding bars and the number box beside each: what the box shows can be typed back, a number between
the bar's steps or past its end is kept and saved, and dragging still goes by steps.
python tests/test_sliders.py <tools/installer>"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, ".."), os.path.join(HERE, "..", "..", "saves")]
import install  # noqa: E402

bad = []


def check(what, ok):
    if not ok:
        bad.append(what)


bars = {it[0]: it[3] for g in install.TWEAKS.values() for it in g if isinstance(it[3], install.Slider)}
check("there are bars", len(bars) >= 20)
for key, s in bars.items():
    for v in {s.default, *range(s.least, s.most + 1)}:
        back = s.typed(s.short(v))
        check(f"{key}: {s.short(v)} typed back", back is not None and s.short(back) == s.short(v))
        check(f"{key}: {v} kept", s.keep(v) == v)
        check(f"{key}: {v} has a line", bool(s.label(v)))
    check(f"{key}: too much is the most", s.short(s.typed("99999")) == s.short(max(s.default, s.most)))
    check(f"{key}: no number is left alone", s.typed("abc") is None and s.typed("") is None)
    check(f"{key}: a file's bad value is the default", s.keep("x") == s.default)
    check(f"{key}: the default typed", s.typed("default") == s.default)


class Var:
    def __init__(self, v):
        self.v, self.sets = v, 0

    def get(self):
        return self.v

    def set(self, v):
        self.v, self.sets = v, self.sets + 1


class Bar:  # (as ttk's: held to its ends, and it calls its command when it's set)
    def __init__(self, s):
        self.s, self.at, self.command = s, s.default, None

    def set(self, v):
        self.at = min(self.s.hi, max(self.s.lo, float(v)))
        if self.command:
            self.command(str(self.at))


class Line:
    text = ""

    def configure(self, text):
        self.text = text


for key, typed, value, shown in (("contact_effect", "13", 87, "13%"), ("contact_effect", "45%", 300, "45%"),
                                 ("dev_balance", "-7", 93, "Hitters +7%"), ("dev_balance", "hitters 7", 93, "Hitters +7%"),
                                 ("cpu_budget_growth", "4.5", 45, "$4.5M"), ("resign_chance", "57", 107, "57%"),
                                 ("dynasty_trainer", "37", 35, "Original"), ("dynasty_trainer", "83", 83, "83"),
                                 ("injury_length", "390", 390, "390%"), ("arguments", "33", 33, "33%"),
                                 ("chemistry_effect", "off", 0, "Off"), ("cpu_rest_max", "4", 4, "4")):
    s = bars[key]
    var, bar, box, line = Var(s.default), Bar(s), Var(""), Line()
    put, moved, done = install.slider_moves(s, var, bar, box, line)
    bar.command = moved
    put(s.default)
    box.v = typed
    done()
    check(f"{key}: {typed} typed: {var.v} {box.v}", (var.v, box.v) == (value, shown) and line.text == s.label(value))
    bar.set(s.lo + 1.4 * s.step)
    check(f"{key}: dragged by steps", var.v == s.lo + s.step and box.v == s.short(var.v))
    box.v = "abc"
    done()
    check(f"{key}: not a number: back to what it was", box.v == s.short(var.v))

print("sliders: " + ("all right" if not bad else f"{len(bad)} wrong:\n  " + "\n  ".join(bad[:20])))
sys.exit(1 if bad else 0)
