"""Settings save as they're changed (there's no Save button to forget): the Settings tab, a Graphics window and a
Tools page, built with stand-in widgets whose variables call their traces, in an empty game folder.
python tests/test_settings_autosave.py <tools/installer>"""
import os
import sys
import tempfile
from unittest.mock import MagicMock


class Var:
    def __init__(self, master=None, value=None, name=None):
        self.v, self.traces = value, []

    def get(self):
        return "" if self.v is None else self.v

    def set(self, v):
        self.v = v
        for f in list(self.traces):
            f("", "", "write")

    def trace_add(self, mode, f):
        self.traces.append(f)


class BoolVar(Var):
    def get(self):
        return bool(self.v)


class Note:
    """a label: what it says"""
    def __init__(self, *a, **kw):
        self.kw = dict(kw)

    def configure(self, **kw):
        self.kw.update(kw)

    def cget(self, k):
        return self.kw.get(k, "")

    def __getattr__(self, n):
        return MagicMock()


class Frame:
    def __init__(self, *a, **kw):
        pass

    def __getattr__(self, n):
        return MagicMock()

    def after(self, ms, f):  # (run when the test says: time passing)
        later.append(f)
        return len(later)

    def after_cancel(self, i):
        later[i - 1] = None


later = []


def tick():
    while any(later):
        fs, later[:] = list(later), []
        for f in fs:
            if f:
                f()


labels = []


def label(*a, **kw):
    n = Note(*a, **kw)
    labels.append(n)
    return n


tk = MagicMock()
tk.StringVar, tk.BooleanVar, tk.IntVar = Var, BoolVar, Var
tk.ttk.Label = label
tk.ttk.Frame = Frame
buttons = []
tk.ttk.Button = lambda *a, **kw: buttons.append(kw) or MagicMock()
for n in ("ttk", "filedialog", "messagebox", "font", "simpledialog"):
    sys.modules["tkinter." + n] = getattr(tk, n)
sys.modules["tkinter"] = tk
here = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..")
sys.path[:0] = [here, os.path.join(here, "..", "saves")]
import install  # noqa: E402
import settings as ST  # noqa: E402

install.updates_section = lambda *a, **k: None
install.centre = lambda *a, **k: None
root = tempfile.mkdtemp()
fails = []


def check(what, ok):
    print(("ok   " if ok else "FAIL ") + what)
    ok or fails.append(what)


def said():
    return " | ".join(str(n.cget("text")) for n in labels if "Saved" in str(n.cget("text"))
                      or "Not saved" in str(n.cget("text")) or "Back to" in str(n.cget("text")))


# --- the Settings tab
vars_made = []
real_var, real_bool = tk.StringVar, tk.BooleanVar
tk.StringVar = lambda *a, **k: vars_made.append(real_var()) or vars_made[-1]
tk.BooleanVar = lambda *a, **k: vars_made.append(real_bool()) or vars_made[-1]
install.settings_tab(MagicMock(), root, tk, tk.ttk)
tick()
check("the Settings tab has no Save button", not any(b.get("text") == "Save" for b in buttons))
check("opening it writes nothing", not os.path.exists(os.path.join(root, ST.FILE)))
mode, aspect, res, scale, fps, aniso, vsync = vars_made[:7]
vsync.set(not vsync.get())
tick()
check("ticking VSync saves it", ST.read(root).get("vsync") == vsync.get())
mode.set("Windowed")
tick()
check("picking a display mode saves it", ST.read(root).get("display_mode") == "windowed")
# (the test's own pick, as choosing Widescreen in its dropdown does: the aspect ratio and a resolution of that
# shape. A fresh Settings tab takes the desktop's shape, and GitHub's Windows runners have a 4:3 desktop, where
# 1600 x 900 rightly isn't saved)
res.set("1280 x 720")
aspect.set("Widescreen (16:9)")
tick()
res.set("1600 x 9")  # (typing: not finished)
tick()
check("a half-typed resolution isn't saved, and nothing is said", ST.read(root).get("height") != 9
      and "Not saved" not in said())
res.set("1600 x 900")
tick()
check("a typed resolution saves", (ST.read(root).get("width"), ST.read(root).get("height")) == (1600, 900))
res.set("abc")
tick()
check("a wrong one is said only after the person leaves the box (Enter here)", "Not saved" not in said())
install_note = [n for n in labels if n.kw.get("wraplength") == 560][0]
# (leaving the box: the bound FocusOut handler)
binds = [c for c in tk.ttk.Combobox.return_value.bind.call_args_list if c.args[0] == "<FocusOut>"]
binds[0].args[1](None)
tick()
check("leaving it says why it isn't saved", "Not saved" in str(install_note.cget("text")))
res.set("1920 x 1080")
mode.set("Fullscreen")
tick()
aspect.set("Standard (4:3)")  # (shape_changed is bound to the box, run it as the box would)
for c in tk.ttk.Combobox.return_value.bind.call_args_list:
    if c.args[0] == "<<ComboboxSelected>>":
        try:
            c.args[1](None)
        except TypeError:
            pass
tick()
s = ST.read(root)
check("switching to 4:3 saves a 4:3 resolution, and says why the mode changed",
      s.get("width", 0) * 3 < s.get("height", 0) * 4 + 1 and s.get("display_mode") == "borderless" and
      "Saved" in str(install_note.cget("text")) and "Borderless" in str(install_note.cget("text")))

# --- a Graphics window
labels.clear()
buttons.clear()
before = dict(ST.read(root))
install.tweaks_window(MagicMock(), root, tk, tk.ttk, "Graphics")
check("the Graphics window has no Save button", not any(b.get("text") == "Save" for b in buttons))
check("opening it changes nothing", ST.read(root) == before)
gv = [v for v in vars_made[7:]]
box = [v for v in gv if isinstance(v, BoolVar)]
if box:
    box[-1].set(not box[-1].get())
    check("a Graphics checkbox saves when ticked", "Saved" in said())
default = [b for b in buttons if b.get("text") == "MVP 05 Default"][0]
default["command"]()
check("MVP 05 Default saves too", "Back to MVP 05 Default" in said())

# --- sharp pixels: the Display tab says the render scale isn't used, and says it when Graphics changes it
labels.clear()
buttons.clear()
ST.write(root, {"sharp_pixels": False})
install.settings_tab(MagicMock(), root, tk, tk.ttk)
sharp_lbl = [n for n in labels if n.kw.get("wraplength") == 260][0]
check("Low res pixels off: nothing beside the render scale", not sharp_lbl.cget("text"))
gfx = [b for b in buttons if b.get("text") == "Graphics..."][0]
n0 = len(vars_made)
gfx["command"]()
sharp_var = [v for v in vars_made[n0:] if isinstance(v, BoolVar)]
idx = [k for k, _t, _x, c in install.TWEAKS["Graphics"] if c is None].index("sharp_pixels")
sharp_var[idx].set(True)
check("ticking Low res pixels in Graphics says the render scale isn't used",
      ST.read(root).get("sharp_pixels") is True and "Not used" in str(sharp_lbl.cget("text")))

# --- the game reads the file with a strict parser: the one that ships has to pass it, and a stray line is healed
import tomllib
ours = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "mvp05-settings.toml")
try:
    with open(ours, "rb") as f:
        shipped = tomllib.load(f)
except tomllib.TOMLDecodeError as e:
    shipped = {}
    print("  ", e)
check("the settings file that ships can be read by the game", len(shipped) > 50)
check("every Launcher setting is in it", all(o_[0] in shipped for v_ in install.TWEAKS.values() for o_ in v_))
with tempfile.TemporaryDirectory() as d_:
    with open(os.path.join(d_, "mvp05-settings.toml"), "w", encoding="utf-8") as f:
        f.write("# a comment\nits second line, without its mark\nvsync = true\n")
    ST.write(d_, {"vsync": False})
    with open(os.path.join(d_, "mvp05-settings.toml"), "rb") as f:
        check("a stray line is healed when a setting's saved", tomllib.load(f) == {"vsync": False})

# --- anti-aliasing, FSR, ultrawide and faster rendering: off as shipped and by default, saved by name
new = {"anti_aliasing": "off", "fsr1": "off", "faster_rendering": False}
check("they ship off", dict(new, ultrawide=False).items() <= shipped.items())
start = len(vars_made)
ST.write(root, {"sharp_pixels": False, "fsr1": "nonsense"})
values, load, _ = install.tweak_controls(MagicMock(), install.TWEAKS["Graphics"], ST.read(root), tk, tk.ttk,
                                         about=lambda *a: None)
check("a name the game doesn't know is off", values()["fsr1"] == "off")
load({})
check("they're off by default", new.items() <= values().items())
for (key, _t, _x, choices), v in zip(install.TWEAKS["Graphics"], vars_made[start:]):
    for name, value in (choices or {}).items():
        v.set(name)
        ST.write(root, values())
        load(ST.read(root))
        check(f"{key}: {name} saves and comes back", ST.read(root)[key] == value and v.get() == name)
for key, value, said_ in (("fsr1", "quality", "FSR"), ("anti_aliasing", "high", "150%"), ("anti_aliasing", "ultra", "200%"),
                          ("anti_aliasing", "medium", "")):
    ST.write(root, dict(new, sharp_pixels=False, **{key: value}))
    labels.clear()
    install.settings_tab(MagicMock(), root, tk, tk.ttk)
    t = str([n for n in labels if n.kw.get("wraplength") == 260][0].cget("text"))
    check(f"the render scale's line with {key} {value}", said_ in t and bool(t) == bool(said_))

# --- ultrawide, an aspect ratio in Settings: its own resolutions, a window on a screen that isn't, and off again
real_desk = install.desktop_resolution
for desk, own in (((1920, 1080), None), ((3440, 1440), "Ultrawide (21:9)"), ((5120, 1440), "Super ultrawide (32:9)")):
    for name, size in (("Ultrawide (21:9)", (2560, 1080)), ("Ultrawide (24:10)", (3456, 1440)),
                       ("Ultrawide (24:9)", (2880, 1080)), ("Super ultrawide (32:9)", (3840, 1080)),
                       ("Triple screen (16:3)", (5760, 1080))):
        install.desktop_resolution = lambda: desk
        ST.write(root, dict(ST.DEFAULTS, width=0, height=0, display_mode="fullscreen"))
        tk.ttk.Combobox.return_value.bind.reset_mock()
        start = len(vars_made)
        install.settings_tab(MagicMock(), root, tk, tk.ttk)
        mode, aspect, res = vars_made[start:start + 3]
        check(f"{desk} starts on 16:9", aspect.get() == "Widescreen (16:9)")

        def shape(name):
            aspect.set(name)
            for c in tk.ttk.Combobox.return_value.bind.call_args_list:
                if c.args[0] == "<<ComboboxSelected>>":
                    try:
                        c.args[1](None)
                    except TypeError:
                        pass
            tick()
            return ST.read(root)
        s = shape(name)
        want = (True, 0, 0, "fullscreen") if name == own else (True, *size, "windowed")
        check(f"{name} on a {desk[0]} x {desk[1]} screen",
              (s["ultrawide"], s["width"], s["height"], s["display_mode"]) == want and s["xbox_720p"] is True)
        start = len(vars_made)
        tk.ttk.Combobox.return_value.bind.reset_mock()  # (from here on, the new tab's)
        install.settings_tab(MagicMock(), root, tk, tk.ttk)
        mode, aspect, res = vars_made[start:start + 3]
        check(f"{name} comes back", aspect.get() == name)
        listed = [c.kwargs["values"] for c in tk.ttk.Combobox.return_value.configure.call_args_list
                  if "Standard (4:3)" in c.kwargs.get("values", ())][-1]
        rare = name in ("Ultrawide (24:10)", "Ultrawide (24:9)", "Triple screen (16:3)")
        check(f"More ratios is {'on' if rare else 'off'} for it", name in listed and
              len(listed) == (7 if rare else 4))
        s = shape("Widescreen (16:9)")
        check("16:9 turns it off", s["ultrawide"] is False)
        s = shape("Standard (4:3)")
        check("4:3 leaves it off", s["ultrawide"] is False and s["width"] * 3 <= s["height"] * 4 + 1)
install.desktop_resolution = real_desk

print("all good" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
