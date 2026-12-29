"""Tools > Draft Class worked through with stand-in widgets: a dynasty and an MVP 06 save picked, the class used, seen
again, and removed.  python tests/test_draft_page.py"""
import os
import sys
import tempfile
import types
from unittest.mock import MagicMock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "..", "saves")]
made = {"button": {}, "combo": [], "label": [], "tree": []}


class W:
    def __init__(self, *_, **k):
        self.k, self.rows, self.at, self.on = dict(k), [], -1, {}

    def configure(self, **k):
        self.k.update(k)

    def current(self, i=None):
        if i is None:
            return self.at
        self.at = i

    def set(self, *_):
        self.at = -1

    def bind(self, e, f):
        self.on[e] = f

    def get_children(self):
        return list(range(len(self.rows)))

    def delete(self, *_):
        self.rows = []

    def insert(self, *_, values=()):
        self.rows.append(values)

    def __getattr__(self, n):
        if n.startswith("__"):
            raise AttributeError(n)
        return lambda *a, **k: None


def kind(where, key=None):
    def make(*a, **k):
        w = W(*a, **k)
        if key:
            made[where][k[key]] = w
        else:
            made[where].append(w)
        return w
    return make


ttk = types.SimpleNamespace(Frame=W, Scrollbar=W, Label=kind("label"), Button=kind("button", "text"),
                            Combobox=kind("combo"), Treeview=kind("tree"))
tk = MagicMock()
sys.modules.update({"tkinter": tk, "tkinter.ttk": tk.ttk, "tkinter.filedialog": tk.filedialog,
                    "tkinter.messagebox": tk.messagebox, "tkinter.font": tk.font})
import draft05 as D  # noqa: E402
import install  # noqa: E402
import saves05 as S  # noqa: E402

root = tempfile.mkdtemp()
people = [dict(id=f"{i:08x}", first="A", last=f"B{i}", college="State", year=2 + i % 2, position=[1, 0][i % 2], bats=2, throws=1,
               second=11, number=1, height=20, weight=80, skin=0, stance=0, pitcher=i % 2 == 1, vs=[dict(contact=50, power=50, left=30,
               center=30, right=40)] * 2, pitching=dict(stamina=50, pickoff=1, control=50, velocity=90, delivery=0),
               pitches=[dict(kind=0, movement=0, control=0, velocity=0, way=0)] * 4, **{r: 5 for r in D.RATINGS}) for i in range(20)]
for p in people:
    if not p["pitcher"]:
        del p["pitching"], p["pitches"]
S.list_saves = lambda r: [dict(id="3243E3843952", name="KCR", type="Dynasty"), dict(id="X", name="R", type="Rosters")]
D.saves06 = lambda f: [dict(path="p", name="Six", kind="Dynasty", when=0)] if f == "/six" else []
D.read06 = lambda p: people
refresh = install.draft_class_tool(W(), root, tk, ttk)
mine, theirs = made["combo"]
tree, note, b = made["tree"][0], made["label"][-1], made["button"]
use, off, pick = b["Use this class"], b["Remove"], next(w for t, w in b.items() if t.startswith("MVP06"))
assert mine.k["values"] == ["KCR  (Dynasty)"] and mine.at == 0 and not tree.rows
assert use.k["state"] == off.k["state"] == "disabled"
tk.filedialog.askdirectory.return_value = "/none"
pick.k["command"]()
assert "no MVP 06 saves" in note.k["text"]
tk.filedialog.askdirectory.return_value = "/six"
pick.k["command"]()
assert theirs.at == 0 and len(tree.rows) == 20 and use.k["state"] == "normal"
assert tree.rows[1] == (2, "A B1", "SP", "State", "Senior", "S/L"), tree.rows[1]
use.k["command"]()
assert "20 players from Six" in note.k["text"] and off.k["state"] == "normal" and len(tree.rows) == 20
with open(os.path.join(root, D.FOLDER, "3243E3843952-used.txt"), "w") as f:
    f.write("2008\t0000ABCD\t00000000\tA\tB0\tState\t2\t1\n")
refresh()
assert "1 already drafted" in note.k["text"] and len(tree.rows) == 19 and theirs.k["values"] == ["Six  (Dynasty)"]
theirs.current(0)
theirs.on["<<ComboboxSelected>>"]()
assert len(tree.rows) == 19 and "Already drafted: 1." in note.k["text"], note.k["text"]
tk.messagebox.askyesno.return_value = True
off.k["command"]()
assert not tree.rows and "own rookies" in note.k["text"] and off.k["state"] == "disabled"
print("ok")
