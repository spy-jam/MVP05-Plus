"""Settings save as they're changed (there's no Save button to forget): the Settings tab, its Graphics page and a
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

    def bind(self, event, f, add=None):
        mapped.append((event, f))

    def after(self, ms, f):  # (run when the test says: time passing)
        later.append(f)
        return len(later)

    def after_cancel(self, i):
        later[i - 1] = None


later, mapped = [], []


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
install_note = [n for n in labels if n.kw.get("wraplength") == 600][0]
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

# --- the Graphics settings, a page of the Settings tab
labels.clear()
buttons.clear()
before = dict(ST.read(root))
start = len(vars_made)
back, _ = install.tweaks_page(MagicMock(), root, tk, tk.ttk, "Graphics", label())
check("the Graphics page has no Save button", not any(b.get("text") == "Save" for b in buttons))
check("opening it changes nothing", ST.read(root) == before)
gv = vars_made[start:]
box = [v for v in gv if isinstance(v, BoolVar)]
if box:
    box[-1].set(not box[-1].get())
    check("a Graphics checkbox saves when ticked", "Saved" in said())
back()
check("MVP 05 Default saves too", "Back to MVP 05 Default" in said())

# --- sharp pixels: the Graphics page says the render scale isn't used, and says it when that changes
labels.clear()
buttons.clear()
ST.write(root, {"sharp_pixels": False})
n0 = len(vars_made)
install.settings_tab(MagicMock(), root, tk, tk.ttk)
sharp_lbl = [n for n in labels if n.kw.get("wraplength") == 260][0]
check("Low res pixels off: nothing beside the render scale", not sharp_lbl.cget("text"))
check("no windows to open from Settings", not any("..." in str(b.get("text")) for b in buttons))
sharp_var = vars_made[-len(install.TWEAKS["Graphics"]) - len(install.TWEAKS["Audio"]):]
sharp_var[[k for k, *_ in install.TWEAKS["Graphics"]].index("sharp_pixels")].set(True)
[f(None) for e, f in mapped if e == "<Map>"]  # (back on the Display page)
check("ticking Low res pixels in Graphics, then Display, says the render scale isn't used",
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
both = install.TWEAKS["Display"] + install.TWEAKS["Graphics"]
values, load, _ = install.tweak_controls(MagicMock(), both, ST.read(root), tk, tk.ttk,
                                         about=lambda *a: None)
check("a name the game doesn't know is off", values()["fsr1"] == "off")
load({})
check("they're off by default", new.items() <= values().items())
for (key, _t, _x, choices), v in zip(both, vars_made[start:]):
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
        rare = name in ("Ultrawide (24:10)", "Ultrawide (24:9)", "Super ultrawide (32:9)",
                         "Triple screen (16:3)") and name != own
        check(f"More ratios is {'on' if rare else 'off'} for it", name in listed and
              len(listed) == (7 if rare else 4 if own == "Super ultrawide (32:9)" else 3))
        s = shape("Widescreen (16:9)")
        check("16:9 turns it off", s["ultrawide"] is False)
        s = shape("Standard (4:3)")
        check("4:3 leaves it off", s["ultrawide"] is False and s["width"] * 3 <= s["height"] * 4 + 1)
install.desktop_resolution = real_desk

# --- each page's Defaults leaves the other pages' settings
ST.write(root, dict(ST.DEFAULTS, render_percent=50, vsync=False, fsr1="quality", audio_output=1))
buttons.clear()
install.settings_tab(MagicMock(), root, tk, tk.ttk)
display, = [b["command"] for b in buttons if b.get("text") == "Defaults"]
graphics, audio = [b["command"] for b in buttons if b.get("text") == "MVP 05 Default"]
ST.write(root, {"rain": 2})
display()
s = ST.read(root)
check("Display's Defaults", s["vsync"] is True and
      (s["render_percent"], s["fsr1"], s["rain"], s["audio_output"]) == (100, "off", 2, 1))
ST.write(root, {"vsync": False, "fsr1": "quality"})
graphics()
s = ST.read(root)
check("Graphics' default", s["rain"] == 0 and (s["vsync"], s["fsr1"], s["audio_output"]) == (False, "quality", 1))
audio()
check("Audio's default", ST.read(root)["audio_output"] == 0)

# --- a 4:3 screen: Widescreen has a resolution to pick that is widescreen, and its own is refused without an error
install.desktop_resolution = lambda: (1024, 768)
ST.write(root, dict(ST.DEFAULTS, width=0, height=0))
tk.ttk.Combobox.return_value.bind.reset_mock()
n43 = len(vars_made)
install.settings_tab(MagicMock(), root, tk, tk.ttk)
tick()
aspect43 = next(x for x in vars_made[n43:] if x.get() == "Standard (4:3)")
res43 = next(x for x in vars_made[n43:] if str(x.get()).startswith("Current desktop"))
aspect43.set("Widescreen (16:9)")
for c_ in tk.ttk.Combobox.return_value.bind.call_args_list:
    if c_.args[0] == "<<ComboboxSelected>>":
        try:
            c_.args[1](None)
        except TypeError:
            pass
tick()
check("Widescreen on a 4:3 screen saves", (ST.read(root)["width"], ST.read(root)["height"]) == (1280, 720))
res43.set("Current desktop resolution (1024 x 768)")
tick()
check("a 4:3 screen's own resolution isn't saved as widescreen", ST.read(root)["width"] == 1280)
install.desktop_resolution = real_desk

# --- Xbox video mode: xbox_720p and tv_480p as one choice; 720p isn't offered in 4:3 and comes back after it
def video_tab(**kw):
    ST.write(root, dict(ST.DEFAULTS, width=1920, height=1080, **kw))
    tk.ttk.Combobox.return_value.bind.reset_mock()
    n = len(vars_made)
    install.settings_tab(MagicMock(), root, tk, tk.ttk)
    tick()
    v = next(x for x in vars_made[n:] if str(x.get()) in ("720p (default)", "480p", "480p TV"))
    return v, vars_made[n + 1]


def flags():
    tick()
    return ST.read(root)["xbox_720p"], ST.read(root)["tv_480p"]


def pick_shape(aspect, name):
    aspect.set(name)
    for c in tk.ttk.Combobox.return_value.bind.call_args_list:
        if c.args[0] == "<<ComboboxSelected>>":
            try:
                c.args[1](None)
            except TypeError:
                pass


for p7, tv, name in ((True, False, "720p (default)"), (False, False, "480p"), (True, True, "480p TV"),
                     (False, True, "480p TV")):
    v, _ = video_tab(**{"xbox_720p": p7, "tv_480p": tv})
    check(f"xbox_720p {p7}, tv_480p {tv} is {name}", v.get() == name)
v, shape_v = video_tab()
v.set("480p")
check("480p saves", flags() == (False, False))
v.set("480p TV")
check("480p TV saves", flags() == (False, True))
v.set("720p (default)")
check("720p saves", flags() == (True, False))
pick_shape(shape_v, "Standard (4:3)")
check("4:3 is 480p", v.get() == "480p" and flags() == (False, False))
pick_shape(shape_v, "Widescreen (16:9)")
check("720p comes back in 16:9", v.get() == "720p (default)" and flags() == (True, False))
v.set("480p")
pick_shape(shape_v, "Standard (4:3)")
pick_shape(shape_v, "Widescreen (16:9)")
check("and so does 480p", v.get() == "480p" and flags() == (False, False))

print("all good" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
