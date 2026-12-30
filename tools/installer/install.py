"""MVP05-Plus Launcher. Install: puts your own discs' game files where the game looks for them, in the folder the installer is in.

  Xbox disc (required)        every file, into assets/ (as Mad Dog's original asks for by hand)
  GameCube disc (optional)    only the 11 files the button art needs, read into a temporary folder, made into
                              gc_icons/ (tools/gc_layout/make_icons.py), then deleted
  PS2 disc (optional)         the same for ps2_icons/ (tools/ps2_layout/make_ps2_icons.py)

Nothing is written anywhere else: no registry, no shortcuts, no Program Files. Deleting the folder removes it all.

Save backups: the game's backups of your saves (save backups/), listed and restored.

  MVP05-Plus-Launcher.exe                       the window
  MVP05-Plus-Launcher.exe --xbox X [--gamecube G] [--ps2 P] [--dir D]   installing without it
"""
import argparse
import collections
import datetime
import json
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ("gc_layout", "ps2_layout", "saves", os.path.join("saves", "mvp05", "lib"), "audio"):  # bundled beside this when frozen
    for base in (os.path.join(HERE, "..", sub), os.path.join(getattr(sys, "_MEIPASS", HERE), sub)):
        if os.path.isdir(base) and base not in sys.path:
            sys.path.insert(0, base)

import discs  # noqa: E402

VERSION = "Beta 4.2"
VERSION = os.environ.get("MVP05_TEST_VERSION") or VERSION  # Test-Updater.cmd: pretend to be older
GAME = "MVP05-Plus"


def game_dir():
    """The folder with MVP05.exe: the installer's own (frozen), else the repository's root."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.abspath(os.path.join(HERE, "..", ".."))


class Log:
    """Messages, and one progress bar across the whole install: the steps (plan) each get a share of the bar by how
    long they usually take; status shows "Step 2 of 3: ..." with the time so far."""
    def __init__(self, say=print, progress=None, status=None):
        self.say, self.progress, self.status = say, progress, status
        self.steps, self.at, self.label, self.started = [], -1, "", 0.0
        self._timer = None

    def plan(self, steps):
        """steps: [(label, seconds it usually takes)]"""
        self.steps, self.at = list(steps), -1

    def step(self, label=None):
        """On to the next step of the plan."""
        import time
        if self.at >= 0:
            self.part(1.0)
        self.at = min(self.at + 1, len(self.steps) - 1)
        self.label = label or (self.steps[self.at][0] if self.steps else "")
        self.started = time.monotonic()
        self.part(0.0)
        self.show_status()

    def show_status(self):
        if self.status and self.steps:
            import time
            t = int(time.monotonic() - self.started)
            self.status(f"Step {self.at + 1} of {len(self.steps)}: {self.label}  ({t // 60}:{t % 60:02d})")

    def part(self, f):
        """This far (0 to 1) through the current step."""
        if not self.progress:
            return
        if not self.steps or self.at < 0:
            return self.progress(f)
        total = sum(s for _, s in self.steps)
        before = sum(s for _, s in self.steps[:self.at])
        self.progress((before + min(max(f, 0.0), 1.0) * self.steps[self.at][1]) / total)

    def timed(self, seconds):
        """For work that can't say how far it is: the bar moves on by the time it usually takes, slowing as it nears the
        end of the step's share so it never sits full while there's still work."""
        log = self

        class Timer:
            def __enter__(self):
                import threading, time, math
                self.stop = threading.Event()

                def tick():
                    t0 = time.monotonic()
                    while not self.stop.wait(0.25):
                        t = time.monotonic() - t0
                        f = 0.9 * t / seconds if t < seconds else 0.9 + 0.08 * (1 - math.exp(-(t - seconds) / seconds))
                        log.part(f)
                        log.show_status()
                threading.Thread(target=tick, daemon=True).start()
                return self

            def __exit__(self, *a):
                self.stop.set()
        return Timer()

    def finish(self, text):
        if self.progress:
            self.progress(1.0)
        if self.status:
            self.status(text)


def need_space(folder, nbytes):
    free = shutil.disk_usage(folder).free
    if free < nbytes + (64 << 20):
        raise discs.DiscError(f"not enough room: {nbytes / 2**30:.1f} GB needed, {free / 2**30:.1f} GB free")


def install_xbox(src, root, log):
    assets = os.path.join(root, "assets")
    with discs.open_xbox(src) as d:
        # (another MVP05-Plus's assets folder has this list too: it isn't one of the game's files)
        files = {p: v for p, v in d.files().items() if p != MANIFEST}
        # (a finished install: installing again copies every file, so one that's damaged but the right size is put right;
        # an unfinished one goes on where it stopped)
        again = os.path.isfile(os.path.join(assets, MANIFEST)) and not (
            os.path.isdir(src) and os.path.realpath(d.path) == os.path.realpath(assets))
        todo = {}
        for p, (_, n) in files.items():
            dest = os.path.join(assets, *p.split("/"))
            if again or not (os.path.isfile(dest) and os.path.getsize(dest) == n):
                todo[p] = (dest, n)
        total = sum(n for _, n in todo.values())
        log.say(f"Xbox disc: MVP Baseball 2005, {len(files)} files"
                + (f", copying {len(todo)} ({total / 2**20:.0f} MB)" if todo else ", already in assets"))
        if todo:
            need_space(root, total)
        done = [0]

        def step(n):
            done[0] += n
            log.part(done[0] / total)

        for p, (dest, _) in sorted(todo.items()):
            d.copy(p, dest, step)
        with open(os.path.join(assets, MANIFEST), "w") as f:  # what a complete install has: checked at each start
            json.dump({"title": "MVP Baseball 2005 (Xbox)", "files": {p: n for p, (_, n) in files.items()}}, f)
    log.say("Xbox files are in assets.")


MANIFEST = "mvp05-plus-install.json"
# about how long each step takes (seconds), for its share of the progress bar; the art steps can't report progress, so
# the bar moves by these. A faster PC just finishes early
SECONDS = {"xbox": 40, "gamecube": 20, "ps2": 20}
LAUNCHER_FILE = "mvp05-plus-launcher.json"  # the Launcher's own: where DolphinTool / chdman are, once chosen


def load_tools(root):
    discs.TOOL_PATHS.update(launcher_options(root).get("tools") or {})


def launcher_options(root):
    try:
        with open(os.path.join(root, LAUNCHER_FILE)) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def remember_tool(root, tool, path):
    discs.TOOL_PATHS[tool] = path
    set_launcher_option(root, "tools", dict(launcher_options(root).get("tools") or {}, **{tool: path}))


def launcher_option(root, key, default=None):
    return launcher_options(root).get(key, default)


def set_launcher_option(root, key, value):
    p = os.path.join(root, LAUNCHER_FILE)
    data = dict(launcher_options(root), **{key: value})
    with open(p + ".new", "w") as f:  # (all of it or none: a file cut short would lose every choice)
        json.dump(data, f, indent=2)
    os.replace(p + ".new", p)


def emulator_dirs(to):
    """Where Dolphin keeps its GameCube cards (.raw, and .gci folders) or PCSX2 its memory cards, that are there."""
    home = os.path.expanduser("~")
    docs = os.path.join(home, "Documents")
    appdata = os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming"))
    out = {"GameCube": [os.path.join(appdata, "Dolphin Emulator", "GC"), os.path.join(docs, "Dolphin Emulator", "GC"),
                        os.path.join(home, ".local", "share", "dolphin-emu", "GC"),
                        os.path.join(home, ".var", "app", "org.DolphinEmu.dolphin-emu", "data", "dolphin-emu", "GC")],
           "PS2": [os.path.join(docs, "PCSX2", "memcards"), os.path.join(home, ".config", "PCSX2", "memcards"),
                   os.path.join(home, ".var", "app", "net.pcsx2.PCSX2", "config", "PCSX2", "memcards")]}.get(to, [])
    return [d for d in out if os.path.isdir(d)]


def dolphin_cards(dirs=None):
    """Dolphin's GameCube memory cards, as its own settings (Config/Dolphin.ini) have them, then any others in its GC
    folder: [(label, "raw" | "folder", path)] that are there, Slot A's first. A card is a .raw file, or in GCI Folder
    mode (Dolphin's default now) a folder of .gci files, GC/<region>/Card A."""
    import configparser
    out, seen = [], set()

    def add(label, kind, path):
        path = os.path.normpath(path)
        if path.lower() not in seen and (os.path.isfile(path) if kind == "raw" else os.path.isdir(path)):
            seen.add(path.lower())
            out.append((label, kind, path))
    for gc in (dirs if dirs is not None else emulator_dirs("GameCube")):
        user = os.path.dirname(gc)
        core = {}
        ini = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            ini.read(os.path.join(user, "Config", "Dolphin.ini"), encoding="utf-8")
            core = {k.lower(): v.strip() for k, v in ini.items("Core")} if ini.has_section("Core") else {}
        except (configparser.Error, OSError, UnicodeDecodeError):
            pass
        for slot in "AB":
            try:
                dev = int(core.get(f"slot{slot.lower()}", "8" if slot == "A" else "255"))
            except ValueError:
                dev = -1
            if dev == 8:  # GCI Folder
                over = core.get(f"gcifolder{slot.lower()}pathoverride")
                for path in ([over] if over else []) + [os.path.join(gc, r, f"Card {slot}") for r in ("USA", "EUR", "JAP")]:
                    add(f"Dolphin Slot {slot} (GCI Folder)", "folder", path)
            elif dev == 1:  # Memory Card (a .raw)
                path = core.get(f"memcard{slot.lower()}path") or os.path.join(gc, f"MemoryCard{slot}.USA.raw")
                add(f"Dolphin Slot {slot} (memory card)", "raw", path)
        try:  # and any others there
            names = sorted(os.listdir(gc))
        except OSError:
            names = []
        for n in names:
            q = os.path.join(gc, n)
            if n.lower().endswith(".raw"):
                add(f"Dolphin card {n}", "raw", q)
            elif os.path.isdir(q):
                for c in sorted(os.listdir(q)) if os.path.isdir(q) else []:
                    if c.lower().startswith("card ") and os.path.isdir(os.path.join(q, c)):
                        add(f"Dolphin {n} {c} folder", "folder", os.path.join(q, c))
    return out


def dolphin_saves(cards=None):
    """The MVP 2005 saves on Dolphin's cards: [(card label, file name, kind, .gci bytes, (kind, path))]"""
    import gccard as GCC
    out = []
    for label, kind, path in (cards if cards is not None else dolphin_cards()):
        try:
            if kind == "raw":
                with open(path, "rb") as f:
                    data = f.read()
                if GCC.is_card(data):
                    for n, g in GCC.Card(data).files().items():
                        out.append((label, n, gc_kind(n), g, (kind, path)))
            else:
                for f in sorted(os.listdir(path)):
                    if f.lower().endswith(".gci") and os.path.getsize(os.path.join(path, f)) < 8 << 20:
                        with open(os.path.join(path, f), "rb") as fh:
                            g = fh.read()
                        if g[:4] == b"GV4E" and len(g) > 0x40:
                            n = bytes(g[8:0x28]).split(b"\0")[0].decode("ascii", "replace")
                            out.append((label, n, gc_kind(n), g, (kind, os.path.join(path, f))))
        except (OSError, GCC.GcCardError):
            continue
    return out


def gc_free_name(gci, taken):
    """The .gci renamed so its file name on the card is not one of taken (the names already on that card or in that
    folder): <name>2, <name>3 ... (file name, bytes)"""
    import dynasty05 as DY
    was = bytes(gci[8:0x28]).split(b"\0")[0].decode("ascii", "replace")
    was = was[was.rindex("_") + 1:-4] if "_" in was and was.endswith(".dat") else "SAVE"
    stem = was.rstrip("0123456789") or was
    for k in range(2, 100):
        fname, out = DY.gc_renamed(gci, stem[:10 - len(str(k))] + str(k))
        if bytes(out[8:0x28]).split(b"\0")[0].decode("ascii") not in taken:
            return fname, out
    raise DY.DynastyError("there's no free name for it on that card")


def emulator_running(to):
    """Whether Dolphin (to "GameCube") or PCSX2 ("PS2") is running (Windows): it keeps its card in memory and would
    write over a card changed under it"""
    if os.name != "nt":
        return False
    import subprocess
    names = ("dolphin",) if to == "GameCube" else ("pcsx2",)
    try:
        r = subprocess.run(["tasklist", "/NH", "/FO", "CSV"], capture_output=True, text=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        return False
    return any(line.strip('"').lower().startswith(names) for line in r.stdout.splitlines())


def write_card(frm, game, to, card, data, what):
    """The new card written over the memory card itself, a copy of the card kept first in
    save backups/memory cards/<date>. True when written."""
    import datetime
    import shutil
    from tkinter import messagebox
    title = "Export"
    while emulator_running(to):
        if not messagebox.askretrycancel(title, f"{'Dolphin' if to == 'GameCube' else 'PCSX2'} is running. Close it "
                                                "first: it keeps the memory card in memory and would write over the "
                                                "change. Then press Retry.", parent=frm):
            return False
    keep = os.path.join(game, "save backups", "memory cards", datetime.datetime.now().strftime("%Y-%m-%d %H-%M-%S"))
    try:
        os.makedirs(keep, exist_ok=True)
        shutil.copy2(card, os.path.join(keep, os.path.basename(card)))
        with open(card + ".new", "wb") as f:
            f.write(data)
        os.replace(card + ".new", card)
    except OSError as e:
        messagebox.showerror(title, f"Nothing was written: {e}.", parent=frm)
        return False
    messagebox.showinfo(title, f"Done: {what} is on your memory card ({os.path.basename(card)}) in place of the save "
                               f"it was built on. Start MVP Baseball 2005 and load it.\n\nThe card as it was is in "
                               f"save backups\\memory cards beside MVP05.exe, if you want it back.", parent=frm)
    return True


def remembered_dir(root, key, to=None):
    """{initialdir: the folder last chosen for key} for a file dialog, when it's still there; else the emulator's
    own folder for that console, when there is one."""
    d = launcher_option(root, key)
    if isinstance(d, str) and os.path.isdir(d):
        return {"initialdir": d}
    found = emulator_dirs(to) if to else []
    return {"initialdir": found[0]} if found else {}


def remember_dir(root, key, path):
    try:
        set_launcher_option(root, key, os.path.dirname(os.path.abspath(path)))
    except OSError:
        pass


def reshuffle(root):
    """The shuffled 162-game schedule dealt anew before the game starts, if it's the one chosen. A season already
    under way keeps the schedule it started with, so this only changes seasons still to come."""
    try:
        import schedules as SCH
        if SCH.current(root) == SCH.SHUFFLED:
            SCH.apply(root, SCH.SHUFFLED)
    except Exception as e:  # never in the way of starting the game
        print(f"schedule: not reshuffled ({e})")


def republish_music(root):
    """The Music tab's list written out again before the game starts: it names the game's songs by where they are, and
    that changes with the mods that are on (or if the folder's been moved)."""
    try:
        import music05 as MU
        MU.publish(root, MU.read(root))
    except Exception as e:  # never in the way of starting the game
        print(f"music: not written again ({e})")


def check_install(root):
    """What's installed, for the window: {exe, xbox, xbox_ok, gamecube, ps2} (texts; xbox_ok True when playable)."""
    assets = os.path.join(root, "assets")
    r = {"exe": os.path.isfile(os.path.join(root, "MVP05.exe"))}
    xbe = os.path.join(assets, "default.xbe")
    if not os.path.isfile(xbe):
        r["xbox"], r["xbox_ok"] = "not installed", False
    else:
        try:
            with open(xbe, "rb") as f:
                tid, name = discs.xbe_title(f.read())
            if tid != discs.XBOX_TITLE:
                raise discs.DiscError(f"assets holds {name or 'another game'}, not MVP Baseball 2005")
            m = os.path.join(assets, MANIFEST)
            if os.path.isfile(m):
                with open(m) as f:
                    want = json.load(f)["files"]
                gone, bad = [], []
                for p, n in want.items():
                    f = os.path.join(assets, *p.split("/"))
                    if not os.path.isfile(f):
                        gone.append(p)
                    elif os.path.getsize(f) != n and not p.lower().endswith("/schedule.big"):  # the Schedule tab's
                        bad.append(p)
                if bad or gone:
                    r["xbox"], r["xbox_ok"] = f"incomplete: {len(bad) + len(gone)} of {len(want)} files missing or " \
                                              f"changed (install it again)", False
                else:
                    r["xbox"], r["xbox_ok"] = f"installed ({len(want)} files, all there)", True
            elif os.path.isfile(os.path.join(assets, "data", "frontend", "shared.big")):
                r["xbox"], r["xbox_ok"] = "installed (put there by hand)", True
            else:
                r["xbox"], r["xbox_ok"] = "incomplete: default.xbe is there but the game's data isn't", False
        except Exception as e:
            r["xbox"], r["xbox_ok"] = f"can't be used: {e}", False
    for kind, name in (("gamecube", "gc_icons"), ("ps2", "ps2_icons")):
        d = os.path.join(root, name)
        if not os.path.isfile(os.path.join(d, "data", "frontend", "shared.big")):
            r[kind] = "not installed (optional)"
        else:
            have = {os.path.relpath(os.path.join(a, f), d).replace(os.sep, "/").lower()
                    for a, _, fs in os.walk(d) for f in fs}
            missing = [f for f in ICON_FILES if f not in have]
            r[kind] = "installed" + (" (an older set, missing " + ", ".join(os.path.basename(m) for m in missing) + ")"
                                     if missing else "")
    return r


GC_DATAFILE = "data/datafile/datafile.big"


def build_art(kind, src, root, log):
    """gc_icons or ps2_icons from a disc; only the art's files are read, into a temporary folder that's deleted."""
    gc = kind == "gamecube"
    opener, names = (discs.open_gamecube, discs.GC_ART_FILES) if gc else (discs.open_ps2, discs.PS2_ART_FILES)
    # and its datafile.big: the stadium lighting setting takes that console's lighting from it
    names = names + [GC_DATAFILE]
    out_name = "gc_icons" if gc else "ps2_icons"
    xbox_data = os.path.join(root, "assets", "data")
    if not os.path.isfile(os.path.join(xbox_data, "frontend", "shared.big")):
        raise discs.DiscError("the Xbox files aren't in assets yet: the art is made from them too")
    tmp = tempfile.mkdtemp(prefix="mvp-installer-")
    try:
        with opener(src) as d:
            log.say(f"{'GameCube' if gc else 'PS2'} disc: reading the {len(names)} files the button art needs")
            discs.extract(d, names, tmp, upper=not gc)
        disc_data = os.path.join(tmp, "data" if gc else "DATA")
        built = os.path.join(tmp, out_name)
        if gc:
            import make_icons as builder
        else:
            import make_ps2_icons as builder
        argv, sys.argv = sys.argv, [builder.__file__, xbox_data, disc_data, built]
        words = io.StringIO()
        try:
            with contextlib.redirect_stdout(words), log.timed(SECONDS[kind]):
                builder.main()
        except SystemExit as e:
            raise discs.DiscError(f"making {out_name} stopped: {e}")
        finally:
            sys.argv = argv
        put_icons(built, os.path.join(root, out_name))
        log.say(f"{out_name} made ({count_files(os.path.join(root, out_name))} files).")
        folder = "gamecube" if gc else "ps2"
        keep = os.path.join(root, folder)
        os.makedirs(keep, exist_ok=True)
        name = GC_DATAFILE if gc else GC_DATAFILE.upper()
        shutil.copyfile(os.path.join(tmp, *name.split("/")), os.path.join(keep, "datafile.big"))
        log.say(f"The {'GameCube' if gc else 'PS2'}'s stadium lighting kept ({folder}\\datafile.big).")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def count_files(d):
    return sum(len(f) for _, _, f in os.walk(d))


def put_icons(src, dest):
    """src's set in place of dest's, the old one kept until the new one is all there."""
    old = dest + ".old"
    shutil.rmtree(old, ignore_errors=True)
    if os.path.exists(dest):
        os.replace(dest, old)
    try:
        shutil.copytree(src, dest)
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        if os.path.exists(old):
            os.replace(old, dest)
        raise
    shutil.rmtree(old, ignore_errors=True)


# what a made set has (make_icons.py / make_ps2_icons.py); an older set may lack some, and the game shows Xbox art
# for whatever's missing
ICON_FILES = ["data/frontend/" + n for n in ("shared.big", "frontend.big", "ingame.big", "igonly.big", "minigame.big")
              ] + [f"data/frontend/load{i}.big" for i in range(8)] + ["data/igshapes/igcrsr.xsh"]


def is_icons_source(src):
    """A folder or a .zip: an icons set someone already made, not a disc."""
    return os.path.isdir(src) or src.lower().endswith(".zip")


def find_set(folder, name):
    """The set in folder: folder itself (it has data/frontend), or a name folder in it or one level further down."""
    def has(d):
        return os.path.isfile(os.path.join(d, "data", "frontend", "shared.big"))
    if has(folder) and os.path.basename(folder.rstrip("/\\")).lower() != ("ps2_icons" if name == "gc_icons" else
                                                                               "gc_icons"):
        return folder
    for d in [os.path.join(folder, name)] + [os.path.join(folder, s, name) for s in sorted(os.listdir(folder))
                                             if os.path.isdir(os.path.join(folder, s))]:
        if has(d):
            return d
    return None


def import_icons(kind, src, root, log):
    """gc_icons or ps2_icons someone already made (a folder, or a .zip with it), copied beside the game."""
    name = "gc_icons" if kind == "gamecube" else "ps2_icons"
    tmp = None
    try:
        if not os.path.isdir(src):
            import zipfile
            tmp = tempfile.mkdtemp(prefix="mvp-installer-")
            try:
                with zipfile.ZipFile(src) as z:
                    for m in z.infolist():
                        target = os.path.realpath(os.path.join(tmp, m.filename))
                        if not target.startswith(os.path.realpath(tmp) + os.sep):
                            raise discs.DiscError(f"{os.path.basename(src)} has a file outside its own folders")
                    z.extractall(tmp)
            except zipfile.BadZipFile:
                raise discs.DiscError(f"{os.path.basename(src)} isn't a zip that can be read")
            folder = tmp
        else:
            folder = src
        found = find_set(folder, name)
        if not found:
            raise discs.DiscError(f"no {name} in {os.path.basename(src) or src} (it should hold data/frontend/shared.big)")
        dest = os.path.join(root, name)
        if os.path.realpath(found) == os.path.realpath(dest):
            log.say(f"{name} is already in place.")
            return
        have = {os.path.relpath(os.path.join(d, f), found).replace(os.sep, "/").lower()
                for d, _, fs in os.walk(found) for f in fs}
        missing = [f for f in ICON_FILES if f not in have]
        put_icons(found, dest)
        log.say(f"{name} copied ({count_files(dest)} files).")
        if missing:
            log.say(f"  It's an older set without {', '.join(os.path.basename(m) for m in missing)}: the game shows "
                    f"Xbox art there. Make a new set from the disc for all of it.")
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def run(root, xbox=None, gamecube=None, ps2=None, log=None):
    load_tools(root)
    """gamecube / ps2: a disc image (the art is made from it), or a gc_icons / ps2_icons folder or .zip (copied)."""
    log = log or Log()
    if not (xbox or gamecube or ps2):
        raise discs.DiscError("choose your Xbox disc, and any GameCube or PS2 disc or icons")
    names = {"gamecube": "GameCube", "ps2": "PS2"}
    steps = [("copying the Xbox game", SECONDS["xbox"])] if xbox else []
    for kind, src in (("gamecube", gamecube), ("ps2", ps2)):
        if src:
            steps.append((f"copying the {names[kind]} button art", 2) if is_icons_source(src) else
                         (f"making the {names[kind]} button art", SECONDS[kind]))
    log.plan(steps)
    if xbox:
        log.step()
        import schedules as SCH
        had = SCH.current(root)
        install_xbox(xbox, root, log)
        if had and had != SCH.ORIGINAL and SCH.current(root) != had:  # (installed again: the disc's schedule.big is back,
            try:                                                      # and the season's length is still the other one's)
                SCH.apply(root, had)
                log.say("Your schedule is back in the game too.")
            except (SCH.ScheduleError, OSError):
                import settings as ST
                ST.write(root, {"season_games": 162})
                log.say("The game has its original schedule again (the Schedule tab has yours).")
    for kind, src in (("gamecube", gamecube), ("ps2", ps2)):
        if src:
            log.step()
            (import_icons if is_icons_source(src) else build_art)(kind, src, root, log)
    if not os.path.isfile(os.path.join(root, "assets", "default.xbe")):
        log.say("The Xbox files aren't in assets yet: choose your Xbox disc too, the game needs it.")
        log.finish("Done (the Xbox game still needs installing)")
    else:
        log.say("Done. Run MVP05.exe.")
        log.finish("Done")


# ---------------------------------------------------------------- the window

def gui(root):
    import tkinter as tk
    from tkinter import filedialog, ttk

    w = tk.Tk()
    centre_popups(tk)
    w.title(f"{GAME} Launcher ({VERSION}) by spy_jam")
    catch_errors(w, root)
    import title_icon
    title_icon.ensure(root)  # the game's icon from the Xbox disc, once it's installed

    def set_icon():
        ico = os.path.join(root, title_icon.ICO)
        if os.name == "nt" and os.path.isfile(ico):
            try:
                w.iconbitmap(default=ico)
            except tk.TclError:
                pass
    set_icon()
    w.resizable(False, False)
    tabs = ttk.Notebook(w)
    tabs.grid(padx=8, pady=8)
    tab = ttk.Frame(tabs, padding=12)
    tabs.add(tab, text="Install")
    saves_tab(tabs, root, tk, ttk)
    schedule_tab(tabs, root, tk, ttk)
    tools_tab(tabs, root, tk, ttk)
    mods_tab(tabs, root, tk, ttk)
    music_tab(tabs, root, tk, ttk)
    settings_tab(tabs, root, tk, ttk)
    fit_to_tab(tabs, min_tab="Settings", least=461)  # (Beta 4.1's height, whatever Settings needs)

    # --- what's installed, with Launch: shown when the game is ready to play
    ready = ttk.Frame(tab)
    ttk.Label(ready, text=f"{GAME} is installed", font=("Segoe UI", 12, "bold")).grid(
        row=0, column=0, columnspan=2, sticky="w")
    ttk.Label(ready, text=root, foreground="#555", wraplength=400, justify="left").grid(
        row=1, column=0, columnspan=2, sticky="w", pady=(0, 10))
    lines = {}
    for i, (k, label) in enumerate((("xbox", "Xbox game"), ("gamecube", "GameCube button art"),
                                    ("ps2", "PS2 button art"))):
        mark = None
        text = ttk.Label(ready)
        text.grid(row=2 + i, column=0, columnspan=2, sticky="w", pady=1)
        lines[k] = (mark, text, label)
    # the game's title art from your Xbox disc (default.xbe's title image), in the top right corner
    art = ttk.Label(ready)
    art.grid(row=0, column=2, rowspan=6, sticky="ne", padx=(12, 0))
    ready.columnconfigure(1, weight=1)
    # double-click the title art: one of spy_jam's dogs, in the empty corner under it (click it to put it away)
    # (laid over the corner, so nothing else on the tab moves; the controller lines wrap short of it meanwhile)
    dog = ttk.Label(ready.master, cursor="hand2")

    def show_dog(*_):
        import random
        folder = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "easter")
        try:
            files = sorted(f for f in os.listdir(folder) if f.endswith(".png"))
        except OSError:
            return
        if not files:
            return
        last = getattr(dog, "file", None)
        pick = random.choice([f for f in files if f != last] or files)
        try:
            dog.picture = tk.PhotoImage(file=os.path.join(folder, pick))
        except tk.TclError:
            return
        dog.file = pick
        dog.configure(image=dog.picture)
        dog.place(relx=1.0, rely=1.0, x=-12, y=-20 - news_box.winfo_height(), anchor="se")  # (above League News)
        dog.lift()
        for x in (pad_adapter, pad_others):  # short of the picture (a wide one is 200 px)
            x.configure(wraplength=360)

    def hide_dog(*_):
        dog.place_forget()
        for x in (pad_adapter, pad_others):
            x.configure(wraplength=520)

    art.bind("<Double-Button-1>", show_dog)
    dog.bind("<Button-1>", hide_dog)

    def show_art():
        if getattr(art, "picture", None):
            return
        try:
            import base64
            with open(os.path.join(root, "assets", "default.xbe"), "rb") as f:
                im = title_icon.title_image(f.read())
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            art.picture = tk.PhotoImage(data=base64.b64encode(buf.getvalue()))
            art.configure(image=art.picture)
        except Exception:  # no picture is fine: the rest of the tab is as it was
            pass

    def show_holiday():
        import holidays
        h = holidays.today()
        if not h:
            holiday.place_forget()
            return
        name, text = h
        folder = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "holiday")
        try:
            holiday.picture = tk.PhotoImage(file=os.path.join(folder, name + ".png"))
        except tk.TclError:
            holiday.picture = None
        holiday.words = ("  " if holiday.picture else "") + text
        holiday.configure(text=holiday.words, image=holiday.picture or "")
        holiday.place(relx=1.0, rely=0.5, anchor="e")
        holiday.lift()
        fit_holiday()

    def fit_holiday(*_):
        # too narrow a row for the words beside the buttons: the emoji alone. Measured whenever the row is laid out
        # (its size known only once the window is shown), the words back when there's room again
        words = getattr(holiday, "words", "")
        if not words or rb.winfo_width() <= 1:
            return
        room = rb.winfo_width() - (change.winfo_x() + change.winfo_width() + 12)
        holiday.configure(text="")
        need = holiday.winfo_reqwidth()  # (the picture alone)
        holiday.configure(text=words)
        if holiday.picture and holiday.winfo_reqwidth() > room >= need:
            holiday.configure(text="")
    rb = ttk.Frame(ready)
    rb.grid(row=6, column=0, columnspan=3, sticky="we", pady=(16, 0))
    # a holiday's message, with its emoji (holidays.py), only on the day: at the right end of the Launch button's
    # row, laid over it (place), so it never changes the tab's size or moves anything
    holiday = ttk.Label(rb, compound="left", font=("Segoe UI", 11, "bold"), foreground="#1a5fb4")
    launch = ttk.Button(rb, text="Launch MVP 05")
    launch.pack(side="left", ipadx=18, ipady=6)
    change = ttk.Button(rb, text="Add or change button art, or reinstall…")
    rb.bind("<Configure>", fit_holiday, add="+")
    change.pack(side="left", padx=10)
    launch_line = ttk.Frame(ready)
    launch_note = ttk.Label(launch_line, text="", foreground="#a33", wraplength=520, justify="left")
    launch_note.grid(row=0, column=0, columnspan=2, sticky="w")
    launch_log = ttk.Button(launch_line, text="Open log")
    # gridded only when there's something to say, so its empty line doesn't push the rest down
    # what Windows sees right now (controllers.py): the adapter and its driver, and the other controllers
    ttk.Label(ready, text="Controllers", font=("Segoe UI", 10, "bold")).grid(row=8, column=0, columnspan=2,
                                                                            sticky="w", pady=(18, 2))
    pad_adapter = ttk.Label(ready, text="Looking…", wraplength=520, justify="left")
    pad_adapter.grid(row=9, column=0, columnspan=2, sticky="w")
    pad_others = ttk.Label(ready, text="", wraplength=520, justify="left")
    pad_others.grid(row=10, column=0, columnspan=2, sticky="w")
    ttk.Label(ready, foreground="#777", wraplength=520, justify="left", text=(
        "Button art follows the controller connected when the game starts.")).grid(
        row=11, column=0, columnspan=2, sticky="w", pady=(4, 0))
    # Player of the Day (potd.py): one MLB player from the disc's rosters, the same for everyone on the same date,
    # with his picture from your own installed game
    potd_card = ttk.Frame(ready)
    potd_pic = ttk.Label(potd_card)
    potd_pic.grid(row=0, column=0, rowspan=4, sticky="nw", padx=(0, 10))
    ttk.Label(potd_card, text="PLAYER OF THE DAY", foreground="#777", font=("Segoe UI", 8, "bold")).grid(
        row=0, column=1, sticky="w")
    potd_name = ttk.Label(potd_card, font=("Segoe UI", 11, "bold"))
    potd_name.grid(row=1, column=1, sticky="w")
    potd_team = ttk.Label(potd_card, foreground="#444")
    potd_team.grid(row=2, column=1, sticky="w")
    potd_line = ttk.Label(potd_card, foreground="#666")
    potd_line.grid(row=3, column=1, sticky="nw")

    def show_potd():
        if getattr(potd_card, "day", None) == datetime.date.today():
            return

        def work():
            import potd
            day = datetime.date.today()
            try:
                p, im = potd.today(root, day)
            except Exception:  # no card is fine: the tab is as it was
                return
            data = None
            if im is not None:
                import base64
                from PIL import Image
                buf = io.BytesIO()
                im.resize((76, 76), Image.LANCZOS).save(buf, format="PNG")
                data = base64.b64encode(buf.getvalue())
            w.after(0, lambda: shown(day, p, data))

        def shown(day, p, data):
            potd_card.day = day
            if data:
                potd_pic.picture = tk.PhotoImage(data=data)
                potd_pic.configure(image=potd_pic.picture)
            potd_name.configure(text=p["name"])
            potd_team.configure(text="  \u00b7  ".join(x for x in (
                f"#{p['number']}" if p["number"] else "", p["pos"], p["team"]) if x))
            potd_line.configure(text=p["line"])
            potd_card.grid(row=12, column=0, columnspan=2, sticky="w", pady=(28, 0))
        threading.Thread(target=work, daemon=True).start()
    # League News, bottom right: the newest dynasty or owner mode in the game, as a page in the browser
    news_box = ttk.Frame(ready)
    news_box.grid(row=12, column=2, sticky="se", pady=(28, 0))
    news_btn = ttk.Button(news_box, text="League News", command=lambda: latest_news())
    news_btn.pack(anchor="e", ipadx=10, ipady=4)
    news_from = ttk.Label(news_box, text="", foreground="#777", font=("Segoe UI", 8))
    news_from.pack(anchor="e", pady=(2, 0))
    ready.rowconfigure(12, weight=1)

    def newest_league():
        import saves05 as S
        try:
            return next((s for s in S.list_saves(root) if s["type"] in ("Dynasty", "Owner Mode")), None)
        except Exception:
            return None

    def show_news_from():
        s = newest_league()
        news_from.configure(text=f"{s['name']} ({s['type']}), {when_text(s['when'])}" if s else
                            "Save a dynasty or owner mode first")
        news_btn.state(["!disabled"] if s else ["disabled"])

    def latest_news():
        s = newest_league()
        if s:
            league_news(ready, root, s["folder"])
        show_news_from()
    tabs.bind("<<NotebookTabChanged>>", lambda e: show_news_from() if tabs.select() == str(tab) else None, add="+")
    colours = {"ok": "#1a7f37", "warn": "#b35900", "none": "#777"}

    def watch_pads():
        import controllers

        def look():
            try:
                st = controllers.status()
            except Exception as e:
                st = e
            w.after(0, lambda: show_pads(st))

        def show_pads(st):
            if st is None:
                pad_adapter.configure(text="Controller status is shown on Windows.", foreground="#777")
            elif isinstance(st, Exception):
                pad_adapter.configure(text=f"Couldn't read the controllers: {st}", foreground="#777")
            else:
                (level, text), line = controllers.summary(st)
                pad_adapter.configure(text=text, foreground=colours[level])
                pad_others.configure(text=line, foreground="#1a7f37" if st["pads"] or st["xinput"] else "#777")
            if st is not None:
                w.after(3000, lambda: threading.Thread(target=look, daemon=True).start())
        threading.Thread(target=look, daemon=True).start()

    # --- the discs
    frm = ttk.Frame(tab)
    ttk.Label(frm, text=f"{GAME} installs into this folder:", font=("Segoe UI", 10, "bold")).grid(
        row=0, column=0, columnspan=3, sticky="w")
    ttk.Label(frm, text=root, foreground="#555").grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))
    kinds = [
        ("xbox", "Xbox disc (required)", [("Xbox image", "*.iso *.xiso"), ("All files", "*.*")], True),
        ("gamecube", "GameCube disc, or a gc_icons folder or .zip someone made (optional, button art)",
         [("GameCube image or icons zip", "*.iso *.gcm *.rvz *.gcz *.ciso *.wia *.zip"), ("All files", "*.*")],
         "gc_icons"),
        ("ps2", "PS2 disc, or a ps2_icons folder or .zip someone made (optional, button art)",
         [("PS2 image or icons zip", "*.iso *.chd *.zip"), ("All files", "*.*")], "ps2_icons"),
    ]
    vars_ = {}
    labels = {}
    for i, (k, label, types, folder_ok) in enumerate(kinds):
        v = tk.StringVar()
        vars_[k] = v
        labels[k] = ttk.Label(frm, text=label)
        labels[k].grid(row=2 + 2 * i, column=0, columnspan=3, sticky="w")
        ttk.Entry(frm, textvariable=v, width=60).grid(row=3 + 2 * i, column=0, sticky="we", pady=(0, 6))

        def pick(v=v, types=types):
            p = filedialog.askopenfilename(filetypes=types)
            if p:
                v.set(os.path.normpath(p))

        ttk.Button(frm, text="Image…", command=pick).grid(
            row=3 + 2 * i, column=1, padx=(6, 0), pady=(0, 6))

        def pickdir(v=v, what=folder_ok):
            p = filedialog.askdirectory(title="The folder with default.xbe" if what is True else f"The {what} folder")
            if p:
                v.set(os.path.normpath(p))
        ttk.Button(frm, text="Folder…", command=pickdir).grid(row=3 + 2 * i, column=2, padx=(6, 0), pady=(0, 6))

    status_text = tk.StringVar(value="")
    ttk.Label(frm, textvariable=status_text, foreground="#444").grid(row=8, column=0, columnspan=3, sticky="w",
                                                                     pady=(8, 0))
    bar = ttk.Progressbar(frm, length=440, mode="determinate", maximum=1.0)
    bar.grid(row=9, column=0, columnspan=3, sticky="we", pady=(2, 4))
    out = tk.Text(frm, width=72, height=8, state="disabled", wrap="word", relief="flat", background="#f4f4f4")
    out.grid(row=10, column=0, columnspan=3, pady=4)
    fb = ttk.Frame(frm)
    fb.grid(row=11, column=0, columnspan=3, sticky="we", pady=(6, 0))
    go = ttk.Button(fb, text="Install")
    go.pack(side="right")
    back = ttk.Button(fb, text="← Back")

    def say(t):
        def f():
            out.configure(state="normal")
            out.insert("end", t + "\n")
            out.see("end")
            out.configure(state="disabled")
        w.after(0, f)

    def show(state=None):
        """The installed view when the game's ready to play, else the discs."""
        r = state or check_install(root)
        ok = r["xbox_ok"] and r["exe"]
        tabs.tab(tab, text="Play" if ok else "Install")  # Install until the game's installed, then Play
        if ok:
            for k, (mark, text, label) in lines.items():
                good = r[k].startswith("installed")
                text.configure(text=f"{label}: {r[k]}", foreground="#1a7f37" if good else "#777")
            frm.grid_remove()
            ready.grid(row=0, column=0, sticky="nwe")
            tab.columnconfigure(0, weight=1)
            show_art()
            show_potd()
            show_holiday()
            show_news_from()
            back.pack(side="left")
            labels["xbox"].configure(text="Xbox disc (installed: leave empty, or choose one to install again)")
        else:
            ready.grid_remove()
            frm.grid(row=0, column=0, sticky="nw")
            if not r["exe"]:
                say("Note: MVP05.exe isn't in this folder. Put MVP05-Plus Launcher in the game's folder.")
            elif r["xbox"] != "not installed":
                say(f"Xbox game: {r['xbox']}")
        return ok

    def progress(x):
        w.after(0, lambda: bar.configure(value=x))

    def status(t):
        w.after(0, lambda: status_text.set(t))

    def work():
        try:
            run(root, **{k: (v.get().strip() or None) for k, v in vars_.items()}, log=Log(say, progress, status))
            w.after(0, lambda: bar.configure(value=1.0))
            import title_icon
            if title_icon.ensure(root, say):
                w.after(0, set_icon)
            r = check_install(root)
            if r["xbox_ok"] and r["exe"]:
                w.after(1200, lambda: (show(r), [v.set("") for v in vars_.values()]))
        except discs.ToolMissing as e:
            w.after(0, lambda e=e: ask_tool(e))  # (e is gone once the except ends)
        except discs.DiscError as e:
            say(f"Stopped: {e}")
        except Exception:
            say("Something went wrong:\n" + traceback.format_exc(limit=4))
        finally:
            w.after(0, lambda: go.configure(state="normal"))

    def ask_tool(e):
        """Where DolphinTool / chdman is, asked once and remembered; then the install goes on."""
        say(str(e))
        p = filedialog.askopenfilename(title=f"Where is {e.exe}?", filetypes=[(e.exe, e.exe), ("Programs", "*.exe")])
        if p:
            remember_tool(root, e.tool, os.path.normpath(p))
            say(f"Using {os.path.normpath(p)}")
            start()

    def start():
        go.configure(state="disabled")
        bar.configure(value=0)
        threading.Thread(target=work, daemon=True).start()

    def offer_bring_over(*_):
        """The first time the Launcher opens in a folder without the game, and on Ctrl+Shift+B: an older MVP05-Plus
        (Beta 1 has no updater) or Mad Dog's MVP05, its game, saves and settings brought in instead of the discs."""
        from tkinter import messagebox
        set_launcher_option(root, "offered_bring_over", True)
        if not messagebox.askyesno("Already have MVP05-Plus?", (
                "Coming from MVP05-Plus Beta 1 or Mad Dog's MVP05?\n\n"
                "Bring over its game, saves, mods, songs and settings, instead of installing from your discs.\n\n"
                "(Ctrl+Shift+B asks again later.)"), parent=w):
            return
        bring_over()

    def bring_over():
        """An older install's game, saves and settings, copied or moved in."""
        import carryover
        from tkinter import messagebox
        old = filedialog.askdirectory(title="Your older MVP05-Plus folder (the one with MVP05.exe)")
        if not old:
            return
        old = os.path.normpath(old)
        try:
            size = carryover.check(old, root)
        except carryover.CarryError as e:
            return messagebox.showinfo("Bring it over", f"That folder can't be used: {e}.", parent=w)
        how = {}
        win = tk.Toplevel(w)
        win.title("Bring it over")
        win.transient(w)
        win.grab_set()
        f = ttk.Frame(win, padding=14)
        f.grid()
        gb = f"{size / 2**30:.1f} GB"
        ttk.Label(f, wraplength=420, justify="left", text=(
            f"Bring over your game, saves, mods, songs and settings from:\n{old} ({gb})")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))
        ttk.Label(f, wraplength=420, justify="left", text=(
            f"Copy: keeps the old folder. Needs {gb} free.\n"
            "Move: needs no extra space. The old folder won't work afterwards.")).grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(0, 12))
        for i, (text, v) in enumerate((("Copy", False), ("Move", True))):
            ttk.Button(f, text=text, command=lambda v=v: (how.update(move=v), win.destroy())).grid(
                row=3, column=i, padx=(0, 6), sticky="w")
        ttk.Button(f, text="Cancel", command=win.destroy).grid(row=3, column=2, sticky="e")
        centre(win)
        win.wait_window()
        if "move" not in how:
            return
        if updater_running():
            return messagebox.showinfo("Bring it over", "Close MVP05.exe first.", parent=w)
        go.configure(state="disabled")
        bar.configure(value=0)
        status("Bringing it over...")

        def job():
            try:
                carryover.bring_over(old, root, how["move"], say, progress)
                import title_icon
                if title_icon.ensure(root, say):
                    w.after(0, set_icon)
                r = check_install(root)
                status("")
                if r["xbox_ok"] and r["exe"]:
                    say("Done: everything's here. The old folder can be deleted once you've checked it all. The "
                        "Launcher restarts now.")
                    # (every tab read this folder when it was empty, and would save that over what's just come in)
                    import updater
                    w.after(2500, lambda: (updater.restart(), w.destroy()))
                else:
                    say(f"Brought over, but the game isn't ready: {r['xbox']}")
            except (OSError, carryover.CarryError) as e:
                status("")
                say(f"Stopped: {e}")
            finally:
                w.after(0, lambda: go.configure(state="normal"))
        threading.Thread(target=job, daemon=True).start()

    def updater_running():
        import updater
        return updater.game_running()

    def launch_says(text, log):
        """a line under the Launch button about the game that didn't start or stopped, with its log"""
        launch_note.configure(text=text)
        if log:
            launch_log.configure(command=lambda: os.startfile(log))
            launch_log.grid(row=1, column=0, sticky="w", pady=(6, 0))
        else:
            launch_log.grid_remove()
        launch_line.grid(row=7, column=0, columnspan=2, sticky="w", pady=(8, 0))

    def do_launch():
        exe = os.path.join(root, "MVP05.exe")
        import gamepad_nav
        import quits
        launch_line.grid_remove()
        gamepad_nav.release()  # the GameCube adapter, if the Launcher was reading it: the game needs it
        reshuffle(root)  # the shuffled schedule, if chosen: a new deal for the seasons to come
        republish_music(root)
        try:
            game = subprocess.Popen([exe], cwd=root, close_fds=True)
        except OSError as e:
            return launch_says(quits.started_badly(e, exe), None)
        import time
        since = time.time()
        # the Launcher stays, minimized: alt-tab to it for the Tools while the game runs. It closes with the game,
        # unless it was brought back up (to patch a save after quitting, say): then it stays until it's closed.
        w.after(800, w.iconify)
        if launcher_option(root, "box_scores", True):  # League News' box scores: read from the game as it plays
            def boxes():
                try:
                    import boxwatch05
                    import updater
                    boxwatch05.watch(root, running=lambda: game.poll() is None or updater.game_running())
                except Exception:  # (never in the game's way: no box scores is all it costs)
                    pass
            threading.Thread(target=boxes, daemon=True).start()

        def watch():
            if game.poll() is None:
                return w.after(1000, watch)
            import updater
            if updater.game_running():  # another MVP05.exe took over (a title launch): wait for that one too
                return w.after(2000, watch)
            try:
                said = quits.after(root, "MVP05", game.returncode, time.time() - since, since)
            except Exception:  # (never in the way of closing)
                said = None
            if said:  # it stopped by itself, or as soon as it opened: the Launcher stays, and says so
                launch_says(*said)
                if w.state() == "iconic":
                    w.deiconify()
                    w.lift()
                tabs.select(0)
                return
            if w.state() == "iconic":
                w.destroy()
        w.after(2000, watch)

    def do_change():
        ready.grid_remove()
        frm.grid(row=0, column=0, sticky="nw")

    go.configure(command=start)
    w.bind_all("<Control-Shift-B>", offer_bring_over)
    w.bind_all("<Control-Shift-b>", offer_bring_over)
    launch.configure(command=do_launch)
    change.configure(command=do_change)
    back.configure(command=lambda: show())
    if not show() and not launcher_option(root, "offered_bring_over", False):
        w.after(600, offer_bring_over)  # the first time, in a folder without the game
    watch_pads()
    import gamepad_nav  # a controller moves around the Launcher too
    gamepad_nav.attach(w, tabs, on_start=lambda: do_launch() if ready.winfo_ismapped() and
                       tabs.index(tabs.select()) == 0 else None)
    tabs.focus_set()
    import updater
    updater.tidy(root)
    if launcher_option(root, "check_updates", True):
        check_for_update(w, root, tk, ttk, quiet=True)
    w.mainloop()


def when_text(t):
    """11-07-2026 3:39 PM"""
    return f"{t.month:02d}-{t.day:02d}-{t.year} {t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def right_click_menu(tree, items_for):
    """A right-click menu on a list's rows: the row under the pointer is picked (kept with the others when it's
    already one of several picked), then items_for(row) gives the menu's [(label, command)]."""
    import tkinter as tk

    def popup(e):
        iid = tree.identify_row(e.y)
        if not iid:
            return
        if iid not in tree.selection():
            tree.selection_set(iid)
        tree.focus(iid)
        m = tk.Menu(tree, tearoff=0)
        for label, cmd in items_for(iid):
            m.add_command(label=label, command=cmd)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()
    tree.bind("<Button-3>", popup)


def open_in_explorer(path):
    os.makedirs(path, exist_ok=True)
    if os.name == "nt":
        os.startfile(path)


def saves_tab(tabs, root, tk, ttk):
    """Saves: your saves or their backups, one switch apart. Import a save opens from your saves."""
    outer = ttk.Frame(tabs, padding=12)
    tabs.add(outer, text="Saves")
    head = ttk.Frame(outer)
    head.grid(row=0, column=0, sticky="we", pady=(0, 6))
    outer.columnconfigure(0, weight=1)
    ttk.Label(head, text="Saves", font=("Segoe UI", 10, "bold")).pack(side="left")
    view = tk.StringVar(value="saves")
    switch = ttk.Frame(head)
    switch.pack(side="right")
    pages = {"saves": ttk.Frame(outer), "backups": ttk.Frame(outer)}
    refresh_current = current_saves_tab(pages["saves"], root, tk, ttk)
    refresh_backups = backups_tab(pages["backups"], root, tk, ttk, refresh_current)
    refresh = {"saves": refresh_current, "backups": refresh_backups}

    def show(*_):
        for k, f in pages.items():
            if k == view.get():
                f.grid(row=1, column=0, sticky="nwe")
            else:
                f.grid_remove()
        refresh[view.get()]()  # each list as it is now when it's looked at
    for value, text in (("saves", "Your saves"), ("backups", "Backups")):
        ttk.Radiobutton(switch, text=text, value=value, variable=view, style="Toolbutton", command=show).pack(
            side="left")
    show()
    outer.bind("<Map>", lambda _: refresh[view.get()]())


def import_window(parent, root, tk, ttk, on_close=None, start=None):
    """Import a save, in a window of its own over the Launcher; your saves listed again when it closes. start: a
    save's path, chosen already (dragged onto the Saves tab)."""
    w = parent.winfo_toplevel()
    for c in w.winfo_children():  # one at a time
        if isinstance(c, tk.Toplevel) and getattr(c, "_import", False):
            c.lift()
            if start and getattr(c, "_use", None):
                c._use(start)
            return
    win = tk.Toplevel(w)
    win._import = True
    win.title("Import a save")
    win.transient(w)
    win.resizable(False, False)
    f = ttk.Frame(win, padding=14)
    f.grid()
    ttk.Label(f, text="Import a save", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w",
                                                                          pady=(0, 2))
    body = ttk.Frame(f)
    body.grid(row=1, column=0, sticky="nwe")
    win._use = import_tool(body, root, tk, ttk, start).use
    bar = ttk.Frame(f)
    bar.grid(row=2, column=0, sticky="e", pady=(12, 0))

    def close():
        win.destroy()
        if on_close:
            on_close()
    ttk.Button(bar, text="Close", command=close).pack(side="right")
    win.protocol("WM_DELETE_WINDOW", close)
    centre(win)


def save_kind(data):
    """What a file looks like, by its size and first bytes: a short description, or None if it's no save."""
    import dynasty05 as DY
    import gccard as GCC
    import owner05 as OW
    import pcdynasty05 as PCD
    import ps2card as PC
    import ps2dynasty05 as PD
    import rosters05 as RO
    n = len(data)
    if data[:4] == b"GV4E":
        return "GameCube save"
    if data[:28] == PC.MAGIC:
        return "PS2 memory card"
    if PC.is_max(data):
        return "PS2 save (.max)"
    if GCC.is_card(data):
        return "GameCube memory card"
    if n in (RO.XBOX_SAVE_SIZE, DY.XB_DYNASTY_SIZE, DY.XB_OFF + OW.XB_LEN):
        return "Xbox save"
    if n in (PCD.HEAD + DY.XB_LEN, PCD.HEAD + OW.XB_LEN):
        return "PC save"
    if n in (RO.SIZE + RO.PC_HEAD, PD.HEAD + PD.SIZE, PD.HEAD + OW.PS2_LEN):
        return "PS2 or PC save"
    if data[:2] == b"\x27\x84":  # a .psu: its folder entry, mode 0x8427
        return "PS2 save (.psu)"
    return None


def saves_in(p, most=64 << 20):
    """[(where, name, what, bytes)] of the saves in a zip or a folder (and the folders in it): an Xbox save's folder
    by its data.dat, other saves by what they look like."""
    out = []
    if os.path.isdir(p):
        for d, dirs, files in os.walk(p):
            if os.path.relpath(d, p).count(os.sep) > 2:
                continue
            for f in sorted(files):
                q = os.path.join(d, f)
                try:
                    if os.path.getsize(q) > most:
                        continue
                    with open(q, "rb") as fh:
                        b = fh.read()
                except OSError:
                    continue
                what = save_kind(b)
                if what:
                    name = os.path.relpath(q, p)
                    out.append((os.path.basename(p), name, what, b))
    else:
        with zipfile.ZipFile(p) as z:
            for i in z.infolist():
                if i.is_dir() or i.file_size > most or "__MACOSX" in i.filename:
                    continue
                b = z.read(i)
                what = save_kind(b)
                if what:
                    out.append((os.path.basename(p), i.filename, what, b))
    return out


def gc_kind(file_name):
    """What an MVP 2005 GameCube save is, by its file name on the card (Rosters_..., Owner Mode_..., Dynasty_...)."""
    return "rosters" if file_name.startswith("Rosters") else "owner mode" if file_name.startswith("Owner") else \
        "dynasty" if file_name.startswith("Dynasty") else "save"


def gc_card_has(card, mode):
    """Why a GameCube card has nothing to build a save of that kind on: what MVP 2005 saves it has, or what's on it"""
    games = card.games()
    mvp = games.get("GV4E", [])
    if mvp:
        return (f"that card has no GameCube MVP 2005 {mode} to build on. Its MVP 2005 saves: "
                + ", ".join(f"{n} ({gc_kind(n)})" for n in mvp)
                + f". In the GameCube game in Dolphin, {'save your rosters once' if mode == 'roster' else 'start a' + ('n owner mode' if mode == 'owner mode' else ' dynasty') + ' and save it'} on this card, then export again")
    other = [g for g in games if g.startswith("GV4")]
    if other:
        return (f"that card's MVP 2005 saves are from the {', '.join(other)} version of the game; only the US version "
                "(GV4E) converts")
    return (f"that card has no MVP 2005 saves ({sum(map(len, games.values()))} saves of other games on it). Is it "
            "the card the game saves to? Dolphin's Config > GameCube shows which card is in Slot A")


def choose_card_save(parent, tk, ttk, found, prompt="There's more than one MVP 2005 save there. Select one:"):
    """One of the MVP 2005 saves on a memory card or in a zip or folder [(where, file, what, save)], picked in a small
    window; None if closed."""
    win = tk.Toplevel(parent)
    win.title("Select a save")
    win.transient(parent.winfo_toplevel())
    f = ttk.Frame(win, padding=12)
    f.grid()
    ttk.Label(f, text=prompt).grid(sticky="w")
    lb = tk.Listbox(f, height=min(8, len(found)), width=56, exportselection=False)
    for folder, name, what, _ in found:
        lb.insert("end", f"{name}: {what}   ({folder})" if what else f"{folder}: {name}")
    lb.selection_set(0)
    lb.grid(sticky="we", pady=8)
    out = {}

    def ok(*_):
        if lb.curselection():
            out["v"] = found[lb.curselection()[0]]
        win.destroy()
    ttk.Button(f, text="Use this one", command=ok).grid(sticky="e")
    lb.bind("<Double-Button-1>", ok)
    centre(win)
    win.grab_set()
    win.wait_window()
    return out.get("v")


def import_tool(frm, root, tk, ttk, start=None):
    """Import a save: a save from another MVP 2005 written into one of your saves here (backed up first), so it
    plays in MVP05-Plus. Rosters from the PS2, PC or another Xbox (Mad Dog's conversion, from his MVP Roster
    Toolkit); dynasties and owner modes from the GameCube (spy_jam's converter), the PS2 and the PC; any of them
    from a PCSX2 or Dolphin memory card."""
    import dynasty05 as DY
    import gccard as GCC
    import gcroster05 as GR
    import owner05 as OW
    import ps2card as PC
    import pcdynasty05 as PCD
    import ps2dynasty05 as PD
    import rosters05 as RO
    import saves05 as S
    from tkinter import filedialog, messagebox

    frm.columnconfigure(1, weight=1)
    ttk.Label(frm, foreground="#666", wraplength=540, justify="left", text=(
        "Brings a save from another version of MVP 2005 into this one. It works with:\n"
        "\u2022  rosters, a dynasty or an owner mode from the PS2 (a .psu, an Action Replay .max, a PCSX2 memory card .ps2, or the .sav file from a save)\n"
        "\u2022  rosters, a dynasty or an owner mode from the GameCube (a Dolphin memory card .raw, or a .gci)\n"
        "\u2022  rosters, a dynasty or an owner mode from the PC (.sav)\n"
        "\u2022  rosters, a dynasty or an owner mode from another Xbox (its data.dat)\n"
        "A zip or a folder with a save in it works too. "
        "The save goes into one of your own saves of the same kind, which is backed up first. To send a save the "
        "other way, to the GameCube, the PS2 or the PC, pick it in your saves and Export.")).grid(
        row=1, column=0, columnspan=2, sticky="w", pady=(0, 12))

    def step(row, n, text):
        ttk.Label(frm, text=f"{n}.", font=("Segoe UI", 9, "bold")).grid(row=row, column=0, sticky="nw", padx=(0, 8))
        ttk.Label(frm, text=text, font=("Segoe UI", 9, "bold")).grid(row=row, column=1, sticky="w")

    step(2, 1, "Choose the save to bring in")
    line = ttk.Frame(frm)
    line.grid(row=3, column=1, sticky="w", pady=(4, 12))
    pick_b = ttk.Button(line, text="Choose a save...")
    pick_b.pack(side="left")
    src_text = ttk.Label(line, text="", foreground="#666")
    src_text.pack(side="left", padx=10)

    step(4, 2, "Pick which of your saves it replaces")
    box = ttk.Combobox(frm, state="readonly", width=48)
    box.grid(row=5, column=1, sticky="w", pady=(4, 2))
    hint = ttk.Label(frm, foreground="#666", wraplength=520, justify="left")
    hint.grid(row=6, column=1, sticky="w", pady=(0, 12))

    step(7, 3, "Import it")
    go_line = ttk.Frame(frm)
    go_line.grid(row=8, column=1, sticky="w", pady=(4, 0))
    go_b = ttk.Button(go_line, text="Import", state="disabled")
    go_b.pack(side="left")
    note = ttk.Label(frm, wraplength=520, justify="left")
    note.grid(row=9, column=1, sticky="w", pady=(8, 0))
    ttk.Label(frm, foreground="#888", wraplength=540, justify="left", text=(
        "Roster conversion by Mad Dog (MVP Roster Toolkit). GameCube conversion (rosters and dynasties) by spy_jam. "
        "PS2 and PC dynasties use both.")).grid(
        row=10, column=0, columnspan=2, sticky="w", pady=(16, 0))
    picked, targets = {}, []
    kinds = {"roster": ("roster save", "rosters"), "dynasty": ("dynasty save", "dynasty"),
             "owner": ("owner mode save", "owner mode")}

    def say(text, colour="#555"):
        note.configure(text=text, foreground=colour)

    def ready():
        go_b.configure(state="normal" if picked.get("kind") and targets and box.current() >= 0 else "disabled")

    def refresh(*_):
        old, kind = box.get(), picked.get("kind")
        targets.clear()

        def fits(s):
            size = os.path.getsize(os.path.join(s["folder"], "data.dat"))
            return (kind == "roster" and size == RO.XBOX_SAVE_SIZE) or \
                (kind == "dynasty" and size == DY.XB_DYNASTY_SIZE and s["type"] == "Dynasty") or \
                (kind == "owner" and size == DY.XB_OFF + OW.XB_LEN and s["type"] == OW.TYP)
        targets.extend(s for s in S.list_saves(root) if fits(s))
        base = targets[0] if targets else next((s for s in S.list_library(root) if fits(s)), None)
        labels = [f"{s['name']} ({when_text(s['when'])})" for s in targets]
        if base:  # or a save of its own, made from one of yours of that kind (one that isn't active will do)
            targets.append(dict(new=True, base=base, name=""))
            labels.append("As a new save\u2026")
        box.configure(values=labels, state="readonly" if labels else "disabled")
        if old in labels:
            box.set(old)
        elif labels:
            box.current(0)
        else:
            box.set("")
        if not kind:
            hint.configure(text="Choose a save first: then your saves of the same kind are listed here.",
                           foreground="#666")
        elif labels:
            hint.configure(text=f"That {kinds[kind][0]} is backed up first. It keeps the name of the save "
                                "it goes into. Or pick As a new save, and name it." if kind in ("dynasty", "owner") else
                           f"That {kinds[kind][0]} is backed up first. Or pick As a new save, and name it.",
                           foreground="#666")
        else:
            hint.configure(text=f"You don't have a {kinds[kind][0]} yet. In the game, " +
                           ("save your rosters once" if kind == "roster" else "start a dynasty and save it"
                            if kind == "dynasty" else "start an owner mode and save it") +
                           ", then come back here.", foreground="#a33")
        ready()

    def pick():
        mine = dolphin_saves()  # (the MVP 2005 saves on Dolphin's own cards, offered first)
        if mine:
            other = ("Somewhere else", "choose a file", "", None)
            which = choose_card_save(frm, tk, ttk, [(x[0], x[1], x[2], x) for x in mine] + [other],
                                     "Your Dolphin cards have MVP 2005 saves. Select one to import:")
            if not which:
                return
            if which[3] is not None:
                use(which[3][4][1])
                return
        p = filedialog.askopenfilename(parent=frm, title="A save from another MVP 2005", filetypes=[
            ("MVP 2005 saves", "*.gci *.raw *.psu *.max *.ps2 *.sav *.dat *.zip"), ("All files", "*.*")],
            **remembered_dir(root, "import_from"))
        if p:
            remember_dir(root, "import_from", p)
            use(p)

    def use(p):
        """The save at p chosen (from the button, or dragged in); an Xbox save's folder stands for its data.dat, and a
        zip or another folder for the save in it (picked from a list when there are more)."""
        if os.path.isdir(p) and os.path.isfile(os.path.join(p, "data.dat")):
            p = os.path.join(p, "data.dat")
        picked.clear()
        say("")
        try:
            on_card = ""
            if os.path.isdir(p) or zipfile.is_zipfile(p):
                try:
                    found = saves_in(p)
                except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as e:
                    raise RO.RosterError(f"that zip can't be read ({e})")
                if not found:
                    raise RO.RosterError(f"there's no MVP 2005 save in that {'folder' if os.path.isdir(p) else 'zip'}")
                which = found[0] if len(found) == 1 else choose_card_save(frm, tk, ttk, found)
                if not which:
                    return
                data, on_card = which[3], f" ({which[1]} in {os.path.basename(p)})"
            else:
                with open(p, "rb") as f:
                    data = f.read()
            if PC.is_max(data):  # an Action Replay save: as the .psu it holds
                say("Unpacking the .max save\u2026")
                frm.update_idletasks()
                data = PC.max_to_psu(data)
                say("")
            if GCC.is_card(data):  # a Dolphin GameCube memory card: one of its MVP 2005 saves, as a .gci
                found = [("GameCube card", n, gc_kind(n), g) for n, g in GCC.Card(data).files().items()]
                if not found:
                    raise GCC.GcCardError(gc_card_has(GCC.Card(data), "save"))
                which = found[0] if len(found) == 1 else choose_card_save(frm, tk, ttk, found)
                if not which:
                    return
                data, on_card = which[3], f" ({which[1]} on the card)"
            if data[:4] == b"GV4E" and b"Rosters" in data[:0x40]:
                GR.read_gc(data)
                picked.update(kind="roster", gc_roster=data, what="GameCube rosters")
            elif data[:4] == b"GV4E" and "Owner".encode("utf-16-be") in data[0x2088:0x2138]:
                meta = OW.read_gc(data)
                picked.update(kind="owner", gc_owner=data, what=f"GameCube owner mode \"{meta['name']}\"")
            elif data[:4] == b"GV4E":
                meta = DY.read_gc(data)
                picked.update(kind="dynasty", data=data, what=f"GameCube dynasty \"{meta['name']}\"")
            elif data[:28] == PC.MAGIC:  # a PS2 memory card: its MVP 2005 roster and dynasty saves
                found, refused = [], []
                for folder, files in PC.Card(data).saves().items():
                    for name, b in files.items():
                        try:
                            if len(b) == RO.SIZE + RO.PC_HEAD:
                                found.append((folder, name, "rosters", RO.read(b)))
                            elif len(b) == PD.HEAD + PD.SIZE:
                                found.append((folder, name, "dynasty", PD.read(b)))
                            elif len(b) == PD.HEAD + OW.PS2_LEN:
                                OW.read_ps2(b)
                                found.append((folder, name, "owner mode", b))
                        except (RO.RosterError, PD.Ps2DynastyError, OW.OwnerError) as e:
                            refused.append(str(e))
                if not found:
                    raise RO.RosterError(refused[0] if refused else "that memory card has no MVP 2005 roster or "
                                                                    "dynasty save on it")
                which = found[0] if len(found) == 1 else choose_card_save(frm, tk, ttk, found)
                if not which:
                    return
                if which[2] == "dynasty":
                    picked.update(kind="dynasty", ps2_dynasty=which[3],
                                  what=f"PS2 dynasty \"{which[3]['name']}\" ({which[1]} on the card)")
                elif which[2] == "owner mode":
                    picked.update(kind="owner", ps2_owner=which[3], what=f"PS2 owner mode ({which[1]} on the card)")
                else:
                    picked.update(kind="roster", save=which[3], what=f"PS2 rosters ({which[1]} on the card)")
            elif len(data) == DY.XB_OFF + OW.XB_LEN:
                m = OW.read_xbox(data)
                picked.update(kind="owner", xbox_owner=data, what=f"Xbox owner mode \"{m['name']}\"")
            elif len(data) == PCD.HEAD + OW.XB_LEN:
                d = OW.read_pc(data)
                picked.update(kind="owner", pc_owner=data, what=f"PC owner mode \"{d['name']}\"")
            elif OW.is_ps2(data):
                d = OW.read_ps2(data)
                picked.update(kind="owner", ps2_owner=data, what=f"PS2 owner mode \"{d['name']}\"")
            elif len(data) == DY.XB_DYNASTY_SIZE:
                m = DY.read_xbox(data)
                picked.update(kind="dynasty", xbox_dynasty=True, data=data, what=f"Xbox dynasty \"{m['name']}\"")
            elif PCD.is_dynasty(data):
                d = PCD.read(data)
                picked.update(kind="dynasty", pc_dynasty=d, what=f"PC dynasty \"{d['name']}\"")
            elif PD.is_dynasty(data):
                d = PD.read(data)
                picked.update(kind="dynasty", ps2_dynasty=d, what=f"PS2 dynasty \"{d['name']}\"")
            elif b"21367" in data[:0x2000]:  # MVP 06's PS2 product code (SLUS-21367)
                raise RO.RosterError("that's an MVP 06 save: these imports are for MVP 2005 saves")
            else:
                try:
                    save = RO.read(data)
                except RO.RosterError:
                    raise RO.RosterError("it isn't an MVP 2005 save this reads: rosters, a dynasty or an owner mode "
                                         "from the PS2, GameCube, PC or Xbox")
                picked.update(kind="roster", save=save, what=f"{save.platform} rosters")
        except (OSError, RO.RosterError, DY.DynastyError, PC.CardError, GR.GcRosterError, PD.Ps2DynastyError,
                PCD.PcDynastyError, OW.OwnerError, GCC.GcCardError) as e:
            src_text.configure(text=f"{os.path.basename(p)}: can't be used ({e})", foreground="#a33")
            return refresh()
        picked["what"] += on_card
        picked["path"] = p
        src_text.configure(text=f"{os.path.basename(p)}: {picked['what']} \u2713", foreground="#1a7f37")
        refresh()

    def go():
        kind, s = picked.get("kind"), targets[box.current()] if box.current() >= 0 else None
        if not kind or not s:
            return
        new_name = None
        if s.get("new"):
            from tkinter import simpledialog
            m = re.search(r'"([^"]+)"', picked.get("what", ""))
            first = (m.group(1) if m else s["base"]["name"])[:S.NAME_MOST]
            if any(t.get("name") == first for t in targets):
                first = first[:S.NAME_MOST - 1] + "2"
            while True:
                new_name = simpledialog.askstring("Import as a new save", (
                    f"A name for the new {kinds[kind][0]} (up to {S.NAME_MOST} letters and digits):"),
                    initialvalue=first, parent=frm)
                if new_name is None:
                    return
                try:
                    new_name = S.check_name(new_name)
                    break
                except S.SaveError as e:
                    messagebox.showinfo("Import as a new save", f"{e}.", parent=frm)
            s = dict(s, name=new_name, folder=s["base"]["folder"])
        elif not messagebox.askyesno("Import a save", (
                f"Replace the {kinds[kind][1]} in \"{s['name']}\" with the {picked['what']} from "
                f"{os.path.basename(picked['path'])}?\n\n\"{s['name']}\" is backed up first (Saves > Backups)."),
                parent=frm):
            return
        dat = os.path.join(s["folder"], "data.dat")
        job = dict(picked)  # (another save picked while this one converts doesn't change it)
        go_b.configure(state="disabled")
        say("Converting...")

        def work():
            try:
                if S.game_running():
                    raise RO.RosterError("close MVP05.exe first: the game keeps its saves open while it runs")
                with open(dat, "rb") as f:
                    mine = f.read()
                if job.get("xbox_owner"):
                    out = OW.xbox_to_xbox(job["xbox_owner"], mine)
                elif job.get("pc_owner"):
                    out = OW.pc_to_xbox(job["pc_owner"], mine)
                elif job.get("ps2_owner"):
                    out = OW.ps2_to_xbox(job["ps2_owner"], mine)
                elif job.get("gc_owner"):
                    out = OW.gc_to_xbox(job["gc_owner"], mine)
                elif job.get("xbox_dynasty"):
                    out = DY.xbox_to_xbox(job["data"], mine)
                elif job.get("pc_dynasty"):
                    out = PCD.to_xbox(job["pc_dynasty"], mine)
                elif job.get("ps2_dynasty"):
                    out = PD.to_xbox(job["ps2_dynasty"], mine)
                elif kind == "dynasty":
                    out = DY.gc_to_xbox(job["data"], mine)
                elif job.get("gc_roster"):
                    out = GR.to_xbox(job["gc_roster"], mine)
                else:
                    out = RO.to_xbox(job["save"], mine)
                if new_name:
                    room = S.room(root, S.kind_of(s["folder"]))
                    S.new_save(root, s["folder"], out, new_name, room)
                    msg = (f"Done. Load \"{new_name}\" in the game." if room else
                           f"Done. The game already has {S.SLOTS} active saves of this type, so \"{new_name}\" isn't "
                           "active: tick it in your saves when you want it in the game.", "#1a7f37")
                else:
                    S.backup_folder(root, s["folder"], f"importing {kinds[kind][1]}")
                    with open(dat + ".new", "wb") as f:
                        f.write(out)
                    os.replace(dat + ".new", dat)
                    msg = (f"Done. Load \"{s['name']}\" in the game. The old save is in Saves > Backups.",
                           "#1a7f37")
            except Exception as e:
                log_failure(root, f"import of {job.get('what')} ({os.path.basename(job['path'])}) into "
                                  f"\"{s['name']}\"", e)
                msg = (f"Nothing was changed: {e}. (Written to MVP05-Plus-Launcher.log beside MVP05.exe too.)",
                       "#a33")
            try:
                frm.after(0, lambda: frm.winfo_exists() and (say(*msg), refresh()))
            except Exception:  # (the window was closed meanwhile: the import is done all the same)
                pass
        threading.Thread(target=work, daemon=True).start()

    pick_b.configure(command=pick)
    go_b.configure(command=go)
    box.bind("<<ComboboxSelected>>", lambda _: ready())
    refresh()
    import dragdrop
    if dragdrop.accept(frm.winfo_toplevel(), lambda paths: use(paths[0])):
        ttk.Label(line, text="or drag it here", foreground="#888").pack(side="left")
    if start:
        use(start)
    refresh.use = use
    return refresh


def catch_errors(w, root):
    """Anything the Launcher didn't expect, from a button or from work in the background, written to
    MVP05-Plus-Launcher.log beside the exe (the Launcher has no console, so it would be lost) and said on screen once."""
    import threading
    shown = []

    def report(what, err, tb):
        try:
            import datetime
            with open(os.path.join(root, "MVP05-Plus-Launcher.log"), "a", encoding="utf-8") as f:
                f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {what}: {err!r}\n"
                        + "".join(traceback.format_exception(type(err), err, tb)) + "\n")
        except OSError:
            pass
        if shown:
            return
        shown.append(1)

        def tell():
            from tkinter import messagebox
            messagebox.showerror("MVP05-Plus Launcher", f"Something went wrong: {err}.\n\nIt's written to "
                                 "MVP05-Plus-Launcher.log beside MVP05.exe: send that file to spy_jam.", parent=w)
        try:
            w.after(0, tell)
        except Exception:
            pass

    w.report_callback_exception = lambda typ, err, tb: report("unexpected error", err, tb)
    threading.excepthook = lambda a: None if a.exc_type is SystemExit else report(
        f"unexpected error in {getattr(a.thread, 'name', 'a thread')}", a.exc_value, a.exc_traceback)


def log_failure(root, what, err):
    """A failed save conversion, written to MVP05-Plus-Launcher.log beside the exe with its traceback, so it can be
    sent on later (a message on screen is easily lost)."""
    try:
        import datetime
        with open(os.path.join(root, "MVP05-Plus-Launcher.log"), "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {what}: {err}\n{traceback.format_exc()}\n")
    except OSError:
        pass


def export_dynasty(frm, folder, name, to, tk, ttk, root=None):
    """Rosters, a dynasty or an owner mode of yours as a GameCube .gci or Dolphin card (spy_jam's converter), a PS2
    save or PCSX2 card, or a PC .sav (to: "GameCube", "PS2" or "PC"), built on one of your own saves of that kind from
    there: it gives the new file its name and its place."""
    import dynasty05 as DY
    import gccard as GCC
    import gcroster05 as GR
    import owner05 as OW
    import pcdynasty05 as PCD
    import ps2card as PC
    import ps2dynasty05 as PD
    import rosters05 as RO
    from tkinter import filedialog, messagebox
    title = f"Export to {to}"
    errors = (OSError, DY.DynastyError, PD.Ps2DynastyError, RO.RosterError, PC.CardError, PCD.PcDynastyError,
              OW.OwnerError, GR.GcRosterError, GCC.GcCardError)
    try:
        with open(os.path.join(folder, "data.dat"), "rb") as f:
            data = f.read()
        owner = len(data) == DY.XB_OFF + OW.XB_LEN
        roster = len(data) == RO.XBOX_SAVE_SIZE
        if owner:
            OW.read_xbox(data)
        elif roster:
            RO.read(data)
        elif len(data) != DY.XB_DYNASTY_SIZE:
            raise DY.DynastyError(f"only roster, dynasty and owner mode saves go to the {to}")
        else:
            DY.read_xbox(data)
    except errors as e:
        messagebox.showinfo(title, f"\"{name}\" can't be exported: {e}.", parent=frm)
        return
    mode = "owner mode" if owner else "roster" if roster else "dynasty"
    start = ("save your rosters once" if roster else
             f"start {'an owner mode' if owner else 'a dynasty'} and save it")
    gc = to == "GameCube"
    how = (f"If you don't have one: in the GameCube game in Dolphin, {start}.\n\n"
           "The Launcher looks on Dolphin's own cards for it first: in GCI Folder mode (Dolphin's default) the new "
           "save goes in that folder beside it; on a .raw memory card it takes the place of the save it's built on "
           "(a copy of the card is kept first). Or choose a .gci or a .raw yourself."
           if gc else
           f"If you don't have one: in the PC game, {start}. Choose that save next (a .sav, where the PC game keeps "
           "its saves).\n\n"
           "It isn't changed: you get a new .sav to put in that folder."
           if to == "PC" else
           f"If you don't have one: in the PS2 game, {start}. Then choose your PCSX2 memory card "
           "(.ps2) next, or that save as a .psu.\n\n"
           "On a memory card it takes the place of the save it's built on (a copy of the card is kept first); from "
           "a .psu you get a new .psu to import (in PCSX2, with a memory card tool such as mymc; on a console, with "
           "uLaunchELF).")
    if not messagebox.askokcancel(title, (
            f"\"{name}\" is built on one of your own {to} {mode} saves.\n\n{how}"
            + ("" if to == "PC" or roster else
               f"\n\nThe {to} keeps each player's last 6 seasons of history, so older seasons are left out.")),
            parent=frm):
        return
    # (root: MVP05.exe's folder; without it, the save's own place in it: hdd/E/UDATA/<title>/<save>)
    game = root or os.path.abspath(os.path.join(folder, *[os.pardir] * 5))
    p = None
    in_folder = None  # (a save from Dolphin's GCI folder: the new one goes in that folder)
    card_pick = None  # (the save picked on a Dolphin .raw card)
    if gc:  # the saves of this kind on Dolphin's own cards, as its settings have them
        want = {"roster": "rosters"}.get(mode, mode)
        mine = [x for x in dolphin_saves() if x[2] == want]
        if mine:
            other = ("Somewhere else", "choose a .gci or a .raw card", "", None, None)
            which = choose_card_save(frm, tk, ttk, [(x[0], x[1], x[2], x) for x in mine] + [other[:3] + (other,)],
                                     f"Select the Dolphin {mode} save \"{name}\" should be built on:")
            if not which:
                return
            pick = which[3]
            if pick[3] is not None:
                kind_, path_ = pick[4]
                p = path_
                if kind_ == "folder":
                    in_folder = os.path.dirname(path_)
                else:
                    card_pick = pick[1]
    if p is None:
        p = filedialog.askopenfilename(parent=frm, title=f"One of your {to} {mode} saves", filetypes=[
        ("GameCube saves and memory cards", "*.gci *.raw") if gc else ("PC saves", "*.sav") if to == "PC" else
            ("PS2 saves and memory cards", "*.psu *.ps2 *.sav"), ("All files", "*.*")],
            **remembered_dir(game, f"export_from_{to}", to))
        if not p:
            return
        remember_dir(game, f"export_from_{to}", p)
        if gc and p.lower().endswith(".gci") and os.path.basename(os.path.dirname(p)).lower().startswith("card "):
            in_folder = os.path.dirname(p)  # (a Dolphin GCI folder)
    try:
        with open(p, "rb") as f:
            base = f.read()
        gc_card = None
        if gc and GCC.is_card(base):  # a Dolphin memory card: its save of this kind, and a copy of the card back
            want = {"roster": "rosters"}.get(mode, mode)
            found = [("GameCube card", n, gc_kind(n), g) for n, g in GCC.Card(base).files().items()
                     if gc_kind(n) == want and card_pick in (None, n)]
            if not found:
                raise GCC.GcCardError(gc_card_has(GCC.Card(base), mode))
            which = found[0] if len(found) == 1 else choose_card_save(frm, tk, ttk, found)
            if not which:
                return
            gc_card, base = (base, which[1]), which[3]
        elif gc and base[:4] != b"GV4E":
            log_failure(game, f"export to the GameCube: {os.path.basename(p)} isn't read as a card",
                        RuntimeError(GCC.describe(base)))
            raise GCC.GcCardError(f"{os.path.basename(p)} isn't read as a GameCube MVP 2005 save (.gci) or a Dolphin "
                                  f"memory card (.raw) ({GCC.describe(base)}). In Dolphin's GCI Folder mode the saves "
                                  "are .gci files in GC/USA/Card A")
        if base[:28] != PC.MAGIC:  # (a PS2 card's saves are looked through below)
            check = {("GameCube", "dynasty"): DY.read_gc, ("GameCube", "owner mode"): OW.read_gc,
                     ("GameCube", "roster"): GR.read_gc, ("PC", "dynasty"): PCD.read, ("PC", "owner mode"): OW.read_pc,
                     ("PC", "roster"): RO.read, ("PS2", "dynasty"): PD.read, ("PS2", "owner mode"): OW.read_ps2,
                     ("PS2", "roster"): RO.read}[(to, mode)]
            try:
                check(base)
            except errors as e:
                messagebox.showinfo(title, f"{os.path.basename(p)} can't be built on: {e}.\n\nChoose one of your own "
                                           f"{to} {mode} saves.", parent=frm)
                return
        if gc:
            fname, out = (OW.xbox_to_gc if owner else GR.xbox_to_gc if roster else DY.xbox_to_gc)(data, base)
            if gc_card:
                out, ext = GCC.Card(gc_card[0]).replace(gc_card[1], out), ".raw"
                stem = os.path.splitext(os.path.basename(p))[0] + " (from MVP05-Plus)"
            else:  # a name of its own (<name>2, or the next free), so it goes on the card beside the one it's built on
                taken = set()
                for x in os.listdir(os.path.dirname(p)) if os.path.isdir(os.path.dirname(p)) else []:
                    if x.lower().endswith(".gci"):
                        try:
                            with open(os.path.join(os.path.dirname(p), x), "rb") as fh:
                                taken.add(fh.read(0x28)[8:].split(b"\0")[0].decode("ascii", "replace"))
                        except OSError:
                            pass
                fname, out = gc_free_name(out, taken)
                stem, ext = fname[:-4], ".gci"
        elif to == "PC":
            out, ext = (OW.xbox_to_pc if owner else RO.to_pc if roster else PCD.to_pc)(data, base), ".sav"
            # a name of its own, beside the save it's built on: the PC game names a save's file by its name
            mine = PCD.pc_name(base)[0]
            taken = {f.lower() for f in os.listdir(os.path.dirname(p))} if os.path.isdir(os.path.dirname(p)) else set()
            for k in range(2, 100):
                fname, renamed = PCD.pc_renamed(out, mine[:15 - len(str(k))] + str(k))
                if fname.lower() not in taken:
                    break
            out, stem = renamed, os.path.splitext(fname)[0]
        else:
            stem = os.path.splitext(os.path.basename(p))[0] + " (from MVP05-Plus)"
            on_card = None
            if base[:28] == PC.MAGIC:  # a memory card: its dynasty (or owner mode), as a .psu
                found = []
                for card_folder, files in PC.Card(base).saves().items():
                    for n, b in files.items():
                        try:
                            if mode == "dynasty" and len(b) == PD.HEAD + PD.SIZE:
                                found.append((card_folder, n, "dynasty", PD.read(b)))
                            elif owner and len(b) == PD.HEAD + OW.PS2_LEN:
                                found.append((card_folder, n, "owner mode", OW.read_ps2(b)))
                            elif roster and len(b) == RO.SIZE + RO.PC_HEAD:
                                found.append((card_folder, n, "rosters", RO.read(b)))
                        except (PD.Ps2DynastyError, OW.OwnerError, RO.RosterError):
                            pass
                if not found:
                    raise PD.Ps2DynastyError(f"that memory card has no MVP 2005 {mode} on it")
                which = found[0] if len(found) == 1 else choose_card_save(frm, tk, ttk, found)
                if not which:
                    return
                card, on_card = base, which
                base = PC.Card(card).saves()[which[0]][which[1]]  # the save's own file: converted as a .sav
            ext, out = (OW.xbox_to_ps2 if owner else RO.to_ps2 if roster else PD.to_ps2)(data, base)
            if on_card:  # back onto a copy of the card, in that save's place
                out, ext = PC.Card(card).replace_file(on_card[0], on_card[1], out), ".ps2"
    except Exception as e:
        log_failure(game,
                    f"export of \"{name}\" to the {to} built on {os.path.basename(p)}", e)
        messagebox.showerror(title, f"Nothing was written: {e}.\n\n(Written to MVP05-Plus-Launcher.log beside "
                                    "MVP05.exe too.)", parent=frm)
        return
    if in_folder and ext == ".gci":  # straight into Dolphin's card folder, beside the save it's built on
        if not messagebox.askokcancel(title, f"Put it in your Dolphin card folder, as {stem}{ext}?\n\n"
                                             f"{in_folder}\n\nThe save it's built on stays as it was.", parent=frm):
            return
        dest = os.path.join(in_folder, stem + ext)
        try:
            with open(dest + ".new", "wb") as f:
                f.write(out)
            os.replace(dest + ".new", dest)
        except OSError as e:
            messagebox.showerror(title, f"Nothing was written: {e}.", parent=frm)
            return
        shown = bytes(out[0x64:0x84]).split(b"\0")[0].decode("latin-1")
        messagebox.showinfo(title, f"Saved {stem}{ext} in your Dolphin card folder.\n\nStart MVP Baseball 2005 in "
                                   f"Dolphin and load it: it's \"{shown}\" on the card. (If Dolphin was running, "
                                   "restart the game so it reads the folder again.)", parent=frm)
        return
    if ext in (".raw", ".ps2"):  # a memory card: written onto the card itself, so the game loads it straight away
        shown = f"\"{name}\""
        pick = messagebox.askyesnocancel(title, f"Write {shown} onto your memory card?\n\n{p}\n\nIt takes the place of "
                                                f"the {mode} it was built on; the rest of the card stays as it is. A "
                                                "copy of the card is kept first.\n\nYes: onto the card. No: save a "
                                                "copy of the card somewhere else instead.", parent=frm)
        if pick is None:
            return
        if pick:
            write_card(frm, game, to, p, out, shown)
            return
    dest = filedialog.asksaveasfilename(parent=frm, title=f"Save the {to} {mode} as", initialdir=os.path.dirname(p),
                                        initialfile=stem + ext, defaultextension=ext,
                                        filetypes=[("PS2 memory cards" if ext == ".ps2" else "GameCube memory cards" if ext == ".raw" else
                   f"{to} saves", "*" + ext)])
    if not dest:
        return
    if os.path.abspath(dest) == os.path.abspath(p) and not messagebox.askyesno(
            title, "That's the save you chose to build on. Replace it?", parent=frm):
        return
    try:
        with open(dest + ".new", "wb") as f:
            f.write(out)
        os.replace(dest + ".new", dest)
    except OSError as e:
        messagebox.showerror(title, f"Nothing was written: {e}.", parent=frm)
        return
    messagebox.showinfo(title, f"Saved {os.path.basename(dest)}.\n\n" + (
        "It's a copy of your memory card with the save in place of the one it was built on (your card isn't "
        "changed). In Dolphin: Config > GameCube, choose it as the card in Slot A (or put it in place of your card, "
        "keeping a copy of that one). The rest of the card is as it was."
        if ext == ".raw" else
        f"If Dolphin uses GCI Folder mode (its default), put it in your card's folder (GC/USA/Card A in Dolphin's "
        "user folder) and start the game. With a .raw memory card: Tools > Memory Card Manager > Import, and choose "
        f"it. It goes on the card beside the {mode} it was built on, under a name of its own."
        if gc else
        f"Put it in the PC game's saves folder and load it there: it's called {PCD.pc_name(out)[0]} in the game. Keep "
        "the file's name: the PC game names a save's file by its name."
        if to == "PC" else
        "It's a copy of your memory card with the save in place of the one it was built on (your card isn't "
        "changed). In PCSX2: Settings > Memory Cards, and put it in a slot. The rest of the card is as it was."
        if ext == ".ps2" else
        f"Import it onto your memory card. It takes the place of the PS2 {mode} it was built on, so delete that one "
        "from the card first if the tool says the save already exists."), parent=frm)


def copy_or_rename(frm, root, folder, rename, done):
    """One of your saves copied under a new name, or renamed (the folder the game uses for the name goes with it)."""
    import saves05 as S
    from tkinter import messagebox, simpledialog
    title = "Rename a save" if rename else "Copy a save"
    try:
        with open(os.path.join(folder, "data.dat"), "rb") as f:
            head = f.read(0x108)
        old = head[0x68:0x88].decode("utf-16-le").split("\0")[0]
    except (OSError, UnicodeDecodeError) as e:
        messagebox.showinfo(title, f"That save can't be read: {e}.", parent=frm)
        return
    first = old if rename else (old[:S.NAME_MOST - 1] + "2")
    while True:
        name = simpledialog.askstring(title, f"{'A new name for' if rename else 'A name for the copy of'} \"{old}\" "
                                             f"(up to {S.NAME_MOST} letters and digits):", initialvalue=first,
                                      parent=frm)
        if name is None or (rename and " ".join(name.split()) == old):
            return
        try:
            new = (S.rename_save if rename else S.copy_save)(root, folder, name)
            break
        except S.SaveError as e:
            messagebox.showinfo(title, f"{e}.", parent=frm)
            first = name
        except OSError as e:
            messagebox.showerror(title, f"Nothing was changed: {e}.", parent=frm)
            return
    done()
    if os.path.basename(os.path.dirname(new)) == S.LIBRARY:
        messagebox.showinfo(title, f"The game already has {S.SLOTS} active saves of this type, so the copy isn't active. "
                                   "Tick it when you want it in the game.", parent=frm)


def delete_save(frm, root, folder, name, done):
    import saves05 as S
    from tkinter import messagebox
    if not messagebox.askyesno("Delete a save", f"Delete \"{name}\"?\n\nIt's backed up first: Saves > Backups "
                                                "brings it back.", parent=frm):
        return
    try:
        S.delete_save(root, folder)
    except (S.SaveError, OSError) as e:
        messagebox.showerror("Delete a save", f"Not deleted: {e}.", parent=frm)
        return
    done()


def league_news(frm, root, folder):
    """The league's news from a dynasty or owner mode, as a page in the browser (news05; nothing written to the
    save): saved in "league news" beside MVP05.exe, an edition a game day for each save (its back issues kept and
    linked), newest opened."""
    import news05 as N
    import webbrowser
    from tkinter import messagebox
    try:
        with open(os.path.join(folder, "data.dat"), "rb") as f:
            data = f.read()
        out = N.publish(root, data, os.path.join(root, "league news"))
    except (N.NewsError, OSError) as e:
        messagebox.showinfo("League News", f"No news from that save: {e}.", parent=frm)
        return
    except Exception as e:
        log_failure(root, "League News", e)
        messagebox.showerror("League News", f"Something went wrong: {e}. It's written to MVP05-Plus-Launcher.log.",
                             parent=frm)
        return
    if os.name == "nt":
        os.startfile(out)
    else:
        webbrowser.open("file://" + out)


def share_save(frm, folder, name):
    """One of your saves as a zip (its folder as the game keeps it), for another MVP05-Plus's Import a save, or an
    Xbox's save tools."""
    from tkinter import filedialog, messagebox
    safe = "".join(c if c.isalnum() or c in " -_()" else "_" for c in name).strip() or "save"
    dest = filedialog.asksaveasfilename(parent=frm, title=f"Share \"{name}\"", defaultextension=".zip",
                                        initialfile=f"{safe} (MVP05-Plus save).zip", filetypes=[("Zip files", "*.zip")])
    if not dest:
        return
    try:
        with zipfile.ZipFile(dest + ".part", "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(os.listdir(folder)):
                p = os.path.join(folder, f)
                if os.path.isfile(p):
                    z.write(p, os.path.basename(folder) + "/" + f)
        os.replace(dest + ".part", dest)
    except OSError as e:
        messagebox.showerror("Share a save", f"Nothing was written: {e}.", parent=frm)
        return
    messagebox.showinfo("Share a save", f"Saved {os.path.basename(dest)}.\n\nIn another MVP05-Plus: Saves, Import a "
                                        "save, and choose the zip.", parent=frm)


def put_away(frm, root, folder, name, done):
    import saves05 as S
    from tkinter import messagebox
    try:
        S.put_away(root, folder)
    except (S.SaveError, OSError) as e:
        messagebox.showerror("Deactivate a save", f"\"{name}\" wasn't deactivated: {e}.", parent=frm)
        return
    done()


def choose_one(frm, tk, ttk, title, text, options):
    """A small window with a list to pick one from: its index, or None."""
    w = tk.Toplevel(frm.winfo_toplevel())
    w.title(title)
    w.transient(frm.winfo_toplevel())
    w.resizable(False, False)
    f = ttk.Frame(w, padding=14)
    f.grid()
    ttk.Label(f, text=text, wraplength=380, justify="left").grid(row=0, column=0, sticky="w", pady=(0, 8))
    box = ttk.Combobox(f, values=options, state="readonly", width=48)
    box.current(0)
    box.grid(row=1, column=0, sticky="we")
    got = [None]

    def ok():
        got[0] = box.current()
        w.destroy()
    bar = ttk.Frame(f)
    bar.grid(row=2, column=0, sticky="e", pady=(12, 0))
    ttk.Button(bar, text="Cancel", command=w.destroy).pack(side="right")
    ttk.Button(bar, text="OK", command=ok).pack(side="right", padx=6)
    centre(w)
    w.grab_set()
    w.wait_window()
    return got[0]


def bring_back(frm, root, lib_folder, tk, ttk, done, swap_for=None):
    """A library save back into the game: when the game is full of that kind, one of its saves is put away in
    exchange (chosen here); when the name is taken, it can come back under another."""
    import saves05 as S
    from tkinter import messagebox, simpledialog
    title = "Activate a save"
    name = None
    while True:
        try:
            if swap_for:
                S.swap(root, swap_for, lib_folder, name)
            else:
                S.bring_back(root, lib_folder, name)
            break
        except S.SlotsFull as e:
            if len(e.saves) > S.SLOTS:  # (swapping one out wouldn't make room)
                messagebox.showinfo(title, f"{len(e.saves)} {e.kind} saves are active, and the game holds {S.SLOTS}. "
                                           f"Untick {len(e.saves) - S.SLOTS + 1} of them first.", parent=frm)
                return
            opts = [f"{s['name']} (last saved {when_text(s['when'])})" for s in e.saves]
            i = choose_one(frm, tk, ttk, title, f"The game holds 4 {e.kind} saves and 4 are ticked. Which one "
                                                f"should be deactivated to make room?", opts)
            if i is None:
                return
            swap_for = e.saves[i]["folder"]
        except S.NameTaken as e:
            name = simpledialog.askstring(title, f"{str(e)[0].upper()}{str(e)[1:]}. Bring this one back under a new "
                                                 f"name (up to {S.NAME_MOST} letters and digits)?",
                                          initialvalue=(S.name_of(lib_folder)[:S.NAME_MOST - 1] + "2"), parent=frm)
            if name is None:
                return
        except (S.SaveError, OSError) as e:
            messagebox.showerror(title, f"Nothing was moved: {e}.", parent=frm)
            return
    done()


def set_active(frm, root, folder, active, tk, ttk, done):
    """A save ticked or unticked in Your saves: into the game (bring_back: asks which save to swap out when the game
    has four of its kind) or out of it into the library."""
    if active:
        bring_back(frm, root, folder, tk, ttk, done)
    else:
        import backups as B
        put_away(frm, root, folder, B.save_name(folder), done)


def current_saves_tab(frm, root, tk, ttk):
    """Your saves: the game's and the ones put away (the save library, past the game's four of a kind), one list.
    Active: ticked saves are in the game; untick one to put it away, tick one to bring it back."""
    import backups as B
    import saves05 as S
    from tkinter import messagebox

    ttk.Label(frm, wraplength=520, justify="left", text=(
        "The game holds 4 saves of each type (dynasty, owner mode, rosters ...). Tick the saves you want active "
        "in the game.")).grid(row=0, column=0, sticky="w", pady=(0, 8))
    tree = ttk.Treeview(frm, columns=("when", "size"), show="tree headings", height=12, selectmode="browse")
    tree.heading("#0", text="Save")
    tree.heading("when", text="Last saved")
    tree.heading("size", text="Size")
    tree.column("#0", width=330, anchor="w")
    tree.column("when", width=160, anchor="w")
    tree.column("size", width=80, anchor="e")
    tree.grid(row=1, column=0, sticky="we")
    boxes = _checkbox_images(tk)
    tree._boxes = boxes  # kept, or Tk drops the images
    frm.columnconfigure(0, weight=1)
    note = ttk.Label(frm, text="", foreground="#666")
    note.grid(row=3, column=0, sticky="w", pady=(6, 0))
    folders, names, live = {}, {}, {}

    def refresh():
        tree.delete(*tree.get_children())
        saves = []
        game = list(B.save_folders(os.path.join(root, "hdd")).values())
        try:
            put = [x["folder"] for x in S.list_library(root)]
        except Exception:
            put = []
        for p, on in [(p, True) for p in game] + [(p, False) for p in put]:
            files = [os.path.join(d, f) for d, _, fs in os.walk(p) for f in fs]
            when = max((os.path.getmtime(f) for f in files), default=os.path.getmtime(p))
            saves.append((B.save_name(p), when, sum(os.path.getsize(f) for f in files), p, on))
        folders.clear(), names.clear(), live.clear()
        for name, when, size, p, on in sorted(saves, key=lambda x: -x[1]):
            iid = tree.insert("", "end", text="  " + name, image=boxes[on], values=(
                when_text(datetime.datetime.fromtimestamp(when)),
                f"{size / 2**20:.1f} MB" if size >= 2**20 else f"{max(1, size // 1024)} KB"))
            folders[iid], names[iid], live[iid] = p, name, on
        over = []  # (a restored backup, or a save put in the folder by hand, can make more than the game shows)
        try:
            for kind in {s["type"] for s in S.list_saves(root)} - {"?"}:
                n = len(S.in_game(root, kind))
                if n > S.SLOTS:
                    over.append(f"{n} {kind} saves are active, but the game only shows {S.SLOTS}: untick {n - S.SLOTS}.")
        except Exception:
            pass
        note.configure(text=" ".join(over) if over else "" if saves else
                       "No saves yet: they appear here once you save in the game.",
                       foreground="#a33" if over else "#666")

    def toggle(iid):
        if iid:
            set_active(frm, root, folders[iid], not live[iid], tk, ttk, refresh)

    def click(e):  # on a row's checkbox, as in Mods
        iid = tree.identify_row(e.y)
        if iid and tree.identify_column(e.x) == "#0" and (
                "image" in str(tree.identify_element(e.x, e.y)).lower() or e.x < 40):
            toggle(iid)
            return "break"
    tree.bind("<Button-1>", click)

    def space(_):
        toggle(tree.focus())
        return "break"
    tree.bind("<space>", space)

    def delete(iid):
        if live[iid]:
            delete_save(frm, root, folders[iid], names[iid], refresh)
        elif messagebox.askyesno("Delete a save", f"Delete \"{names[iid]}\"?\n\nIt's backed up first: Saves > Backups "
                                                  "brings it back.", parent=frm):
            try:
                S.delete_from_library(root, folders[iid])
            except OSError as e:
                messagebox.showerror("Delete a save", f"Not deleted: {e}.", parent=frm)
            refresh()

    def menu(iid):
        f, n = folders[iid], names[iid]
        items = [("Deactivate" if live[iid] else "Activate", lambda: toggle(iid)),
                 ("Open folder", lambda: open_in_explorer(f)),
                 ("League News", lambda: league_news(frm, root, f)),
                 ("Export to GameCube\u2026", lambda: export_dynasty(frm, f, n, "GameCube", tk, ttk, root)),
                 ("Export to PS2\u2026", lambda: export_dynasty(frm, f, n, "PS2", tk, ttk, root)),
                 ("Export to PC\u2026", lambda: export_dynasty(frm, f, n, "PC", tk, ttk, root)),
                 ("Share as a zip\u2026", lambda: share_save(frm, f, n))]
        if live[iid]:  # (a copy or a new name goes into the game, beside the save it's made from)
            items += [("Copy\u2026", lambda: copy_or_rename(frm, root, f, False, refresh)),
                      ("Rename\u2026", lambda: copy_or_rename(frm, root, f, True, refresh))]
        return items + [("Delete\u2026", lambda: delete(iid))]
    right_click_menu(tree, menu)

    bar = ttk.Frame(frm)
    bar.grid(row=2, column=0, sticky="we", pady=(8, 0))
    ttk.Button(bar, text="Import a save\u2026", command=lambda: import_window(frm, root, tk, ttk, refresh)).pack(
        side="left")
    export_btn = ttk.Button(bar, text="Export\u2026", command=lambda: export_menu())
    export_btn.pack(side="left", padx=(6, 0))

    def export_menu():
        """The save picked in the list, to another console: a menu under the button, as the right-click one."""
        sel = tree.selection()
        if not sel:
            note.configure(text="Pick a save in the list first, then Export.", foreground="#a33")
            return
        iid = sel[0]
        m = tk.Menu(frm, tearoff=0)
        for to in ("GameCube", "PS2", "PC"):
            m.add_command(label=f"To {to}\u2026", command=lambda to=to: export_dynasty(
                frm, folders[iid], names[iid], to, tk, ttk, root))
        m.add_separator()
        m.add_command(label="As a zip, to share\u2026", command=lambda: share_save(frm, folders[iid], names[iid]))
        m.tk_popup(export_btn.winfo_rootx(), export_btn.winfo_rooty() + export_btn.winfo_height())
    ttk.Button(bar, text="Open saves folder",
               command=lambda: open_in_explorer(os.path.join(root, "hdd", B.TITLE_UDATA))).pack(side="right")
    ttk.Button(bar, text="Refresh", command=refresh).pack(side="right", padx=6)
    import dragdrop
    if dragdrop.accept(frm, lambda paths: import_window(frm, root, tk, ttk, refresh, start=paths[0])):
        ttk.Label(bar, text="Or drag a save onto this tab.", foreground="#888").pack(side="left", padx=10)
    refresh()
    return refresh


def desktop_resolution():
    """The main screen's resolution in real pixels (not scaled by Windows' display scaling), or None."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        u, g = ctypes.windll.user32, ctypes.windll.gdi32
        dc = u.GetDC(None)
        try:
            w, h = g.GetDeviceCaps(dc, 118), g.GetDeviceCaps(dc, 117)  # DESKTOPHORZRES, DESKTOPVERTRES
        finally:
            u.ReleaseDC(None, dc)
        return (w, h) if w > 0 and h > 0 else None
    except Exception:
        return None


def fit_to_tab(nb, min_tab=None, least=1):
    """a ttk.Notebook as tall as the tab that's open (Tk makes it as tall as its tallest): the other tabs give up
    their height while they're closed and keep the widest tab's width, so the window doesn't jump sideways. On a
    switch the window holds its size while the new tab fills in, then takes its new size in one step. min_tab: the
    tab (by its text) whose height is the window's least; least: that in pixels, when the tab is shorter"""
    st = {"w": 0, "pin": None, "h": 1}
    top = nb.winfo_toplevel()

    def release():
        st["pin"] = None
        try:
            at = "+" + top.geometry().split("+", 1)[1]  # (where it is, as wm geometry has it: no drift)
            top.geometry("")  # (back to its natural size, the open tabs', in one step, where it was)
            top.geometry(at)
        except Exception:
            pass

    def fit(_=None):
        try:
            sel = nb.select()
            tabs_ = nb.tabs()
        except Exception:
            return
        if not st["w"]:
            nb.update_idletasks()
            heights = {t: nb.nametowidget(t).winfo_reqheight() for t in tabs_}
            st["w"] = max((nb.nametowidget(t).winfo_reqwidth() for t in tabs_), default=1)
            if min_tab:  # (a closed tab keeps that tab's height, so no tab is shorter; several: the tallest's)
                want = (min_tab,) if isinstance(min_tab, str) else tuple(min_tab)
                hs = [heights[t] for t in tabs_ if nb.tab(t, "text") in want]
                if hs:
                    st["h"] = max(max(hs), least)
        elif top.winfo_ismapped():
            # (hold the window as it is while the tab changes and fills in)
            if st["pin"] is None:
                top.geometry(f"{top.winfo_width()}x{top.winfo_height()}")
            else:
                top.after_cancel(st["pin"])
            st["pin"] = top.after(80, release)
        # (only the tab closing and the tab opening change: the rest were sized once, so a switch doesn't lay out
        # every tab again, the Players tab's few hundred boxes and all)
        touch = tabs_ if st.get("open") is None else [t for t in tabs_ if t in (st["open"], sel)]
        for t in touch:
            try:
                f = nb.nametowidget(t)
                open_ = t == sel
                f.grid_propagate(open_)
                f.pack_propagate(open_)
                if not open_:
                    f.configure(width=st["w"], height=st["h"])
            except Exception:
                pass
        st["open"] = sel
    nb.bind("<<NotebookTabChanged>>", fit, add="+")
    nb.after_idle(fit)
    return fit


# Game Tweaks, by group (Dynasty a page in the Tools tab, Display, Graphics and Audio pages in Settings): (key in
# mvp05-settings.toml, title, explanation, {choice: value}) for a dropdown, or (key, None, text, None) for a
# checkbox. The first choice is the game's (what an unset key means).
class Slider:
    """A setting picked on a sliding bar, in place of a dropdown's choices: lo to hi in steps, its MVP 05 Default value,
    short(v), the value beside the bar, describe(v), what it does, and marks, the old choices' names by value. The line
    under the bar names the choice the bar is on (if it's one) and says what it does. The value beside the bar is a box
    a number can be typed in, in the units it shows: any whole value from least to most (the bar's ends, or wider where
    the game takes more), between the bar's steps too."""
    def __init__(self, lo, hi, step, default, short, describe, marks=None, least=None, most=None):
        self.lo, self.hi, self.step, self.default = lo, hi, step, default
        self.short, self.describe, self.marks = short, describe, marks or {}
        self.least, self.most = lo if least is None else least, hi if most is None else most

    def snap(self, v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return self.default
        return int(min(self.hi, max(self.lo, self.lo + round((v - self.lo) / self.step) * self.step)))

    def keep(self, v):
        """a saved or typed value, as it is when the game takes it, else the nearest it does"""
        try:
            v = int(v)
        except (TypeError, ValueError, OverflowError):
            return self.default
        return v if v == self.default else min(self.most, max(self.least, v))

    @staticmethod
    def shown(text):
        """the number in what the box shows ("55%", "$4.5M", "Off", "Hitters +10%"), or None"""
        t = str(text).strip().lower()
        m = re.search(r"-?\d+(?:[.,]\d+)?|-?[.,]\d+", t)
        if not m:
            return 0.0 if t in ("off", "even") else None
        n = float(m.group().replace(",", "."))
        return -n if "hitter" in t else n

    def typed(self, text):
        """the value whose number is nearest the one typed, or None when there's no number in it"""
        if str(text).strip().lower() in ("default", self.short(self.default).lower()):
            return self.default
        want = self.shown(text)
        if want is None:  # (a word: the value shown by it, "Never")
            return next((v for v in range(self.least, self.most + 1)
                         if self.short(v).lower() == str(text).strip().lower()), None)
        num = lambda v: v if self.shown(self.short(v)) is None else self.shown(self.short(v))
        return min({self.default, *range(self.least, self.most + 1)},
                   key=lambda v: (abs(num(v) - want), abs(v - self.default), v))

    def label(self, v):
        name = "MVP 05 Default" if v == self.default else self.marks.get(v)
        text = self.describe(v)
        return f"{name}: {text}" if name else text[:1].upper() + text[1:]

def percent(x):
    """a percentage in short: to the half when it's as good as one (a typed 13% is kept as 13.05%), else a tenth"""
    half = round(x * 2) / 2
    return f"{half if half and abs(x - half) <= 0.076 else round(x, 1):g}%"


TWEAKS = {
    "Display": [
        ("anti_aliasing", "Anti-aliasing",
         "Smooths jagged edges, like the foul lines. High and Ultra look best and need a faster PC. With FSR on, "
         "both work as Medium.",
         {"MVP 05 Default: off": "off", "Low (FXAA)": "low", "Medium (SMAA)": "medium",
          "High (150% render scale)": "high", "Ultra (200% render scale)": "ultra"}),
        ("fsr1", "AMD FSR 1",
         "For slower PCs: draws the game smaller, then sharpens it up to your resolution. Used in place of the render "
         "scale.",
         {"MVP 05 Default: off": "off", "Quality (67%)": "quality", "Balanced (59%)": "balanced",
          "Performance (50%)": "performance"}),
    ],
    "Graphics": [
        ("console_lighting", "Stadium lighting",
         "How each console lights the ballparks. GameCube and PS2 have no haze, and need that disc added in Install.",
         {"MVP 05 Default: Xbox": 0, "GameCube": 1, "PS2": 2}),
        ("rain", "Rain",
         "The game only has rain at SBC Park and, at night, Safeco Field. Domes stay dry.",
         {"MVP 05 Default: SBC Park and Safeco Field": 0,
          "Every outdoor park, some games": 1,
          "Every outdoor park, every game": 2}),
        ("faster_rendering", None, "Faster rendering: graphics made ready at startup, for fewer hitches in the stadium", None),
        ("player_full_detail", None, "More detail: better umpires and distant fielders", None),
        ("daylight_parks", None, "Daylight day games: no more dusk at Fenway, Turner Field and others", None),
        ("gamecube_camera", None, "GameCube view: the field 10% closer", None),
        ("gamecube_bars", None, "GameCube bars: thin black bars above and below", None),
        ("sharp_pixels", None, "Low res pixels: square pixels, at the Xbox's 480p or 720p", None),
    ],
    # each list from the least to the most, MVP 05 Default where it falls
    "Audio": [
        ("audio_output", "Audio output",
         "The game mixes for five speakers. Improved plays all of them in stereo; Current leaves some out. Surround "
         "needs Windows set to 5.1.",
         {"Stereo (current)": 0, "Stereo (improved)": 1, "Surround 5.1 (test)": 2}),
        ("gamecube_loudness", None, "GameCube loudness: louder, like the GameCube version", None),
        ("gamecube_stereo", None, "GameCube stereo: slightly narrower (not with Surround 5.1)", None),
    ],
    "Dynasty": [
        ("pitcher_recovery", "Pitchers' rest",
         "How fast pitchers get their stamina back between games. By default, a starter is ready again two days "
         "after a full start and relievers are almost never tired.",
         Slider(25, 100, 5, 100, lambda v: f"{v}%",
                lambda v: f"a starter is ready about {round(200 / v)} days after a full start",
                {25: 'Very slow', 35: 'Slow', 50: 'Five-man rotation', 75: 'A little slower'})),
        ("injury_length", "Injury length",
         "How long injured players stay out. By default, most injuries last a few days to a few weeks and the "
         "worst ones months. How often players get hurt is set by the game's Injury sliders.",
         Slider(25, 300, 25, 100, lambda v: f"{v}%",
                lambda v: f"a 20-day injury lasts {20 * v // 100} days",
                {25: 'Much shorter', 50: 'Shorter', 75: 'A little shorter', 150: 'Longer', 200: 'Much longer', 300: 'Longest'},
                least=10, most=400)),
        ("playing_time_hitters", "Hitters' playing time",
         "How many times a hitter has to bat a game to be happy with his role. A starter bats about 4 times a "
         "game. By default: Indispensable 4.2, Everyday 3.5, Situational 2.65, Backup 1.35.",
         {"MVP 05 Default: Everyday bats 3.5 times a game": 100,
          "Rounded down: Everyday bats 3 times a game": 1,
          "Bench friendly: Everyday bats 2.5 times a game": 2,
          "Strict: Everyday bats 3.8 times a game": 3,
          "Custom...": 0}),
        ("playing_time_pitchers", "Pitchers' playing time",
         "How much a pitcher has to pitch to be happy with his role, by his club's 40th game (and as much again "
         "every 40 games): starts for an Ace, innings for a reliever.",
         {"Much easier: Ace 4 starts, reliever 9 innings": 50,
          "Easier: Ace 6 starts, reliever 13 innings": 75,
          "MVP 05 Default: Ace 8 starts, reliever 17 innings": 100,
          "Harder: Ace 10 starts, reliever 21 innings": 125,
          "Custom...": 0}),
        ("playing_time_closers", "Closers' playing time",
         "Experimental. How often a closer needs a save chance (a save or a blown save) to be happy as a Closer. "
         "Fewer and he counts as a reliever.",
         {"MVP 05 Default: a save chance every 5 games": 20,
          "Easier: a save chance every 7 games": 14,
          "Much easier: a save chance every 10 games": 10,
          "Harder: a save chance every 4 games": 25}),
        ("chemistry_effect", "Team chemistry's effect",
         "How much your club's team chemistry changes its ratings in its games: good chemistry helps, bad hurts. "
         "Needs the game's Team Chemistry Effect option on.",
         Slider(0, 200, 25, 100, lambda v: f"{percent(7 * v / 100)}" if v else "Off",
                lambda v: f"chemistry moves ratings up to {percent(7 * v / 100)} either way" if v else "chemistry doesn't count",
                {0: 'Off', 50: 'Half', 150: 'Strong', 200: 'Double'}, most=300)),
        ("award_full_season", "Short-season awards",
         "In a season shorter than 162 games, award races and All-Star votes count numbers at a 162-game pace, so a "
         "reliever's few great innings don't outweigh a hitter's whole season. The stats themselves don't change.",
         {"MVP 05 Default: the season's real numbers": False,
          "Short season: counted at a 162-game pace": True}),
        ("happiness_debug", "Happiness numbers",
         "Shows the numbers behind each player's happiness on the Current Contract screen, and logs your club's "
         "team chemistry every day to happiness-log.csv.",
         {"MVP 05 Default: hidden": False,
          "Shown, with a daily chemistry log": True}),
        ("dev_speed", "Player development",
         "The chance a player's ratings go up each spring, by his age and star level. By default, a 25-year-old "
         "3-star has a 60% chance, and 3-stars and better always go up until 23.",
         Slider(50, 150, 5, 100, lambda v: f"{v}%",
                lambda v: f"a 25-year-old 3-star improves {round(100 * min(0.6 * v / 100, 0.6 * v / 100 / (0.6 * v / 100 + 0.25)))}% of the time",
                {50: 'Much slower', 70: 'Slower', 85: 'A little slower', 115: 'A little faster', 130: 'Faster', 150: 'Much faster'})),
        ("aging", "Aging",
         "The chance a player's ratings go down each spring, by his age and star level. By default, a 34-year-old "
         "3-star has a 50% chance, and a 37-year-old 80%.",
         Slider(50, 150, 5, 100, lambda v: f"{v}%",
                lambda v: f"a 34-year-old 3-star declines {min(100, round(50 * v / 100))}% of the time",
                {50: 'Much gentler', 70: 'Gentler', 85: 'A little gentler', 115: 'A little harsher', 130: 'Harsher', 150: 'Much harsher'})),
        ("dev_balance", "League balance",
         "By default, hitters gain on pitchers a little every year, and a long dynasty ends up a hitters' league. This "
         "changes how often each side's ratings go up and down each spring.",
         Slider(70, 130, 5, 100, lambda v: "Even" if v == 100 else f"{'Pitchers' if v > 100 else 'Hitters'} +{abs(v - 100)}%",
                lambda v: ("hitters and pitchers develop as the game has them" if v == 100 else
                           f"{'pitchers' if v > 100 else 'hitters'} improve {abs(v - 100)}% more often, "
                           f"{'hitters' if v > 100 else 'pitchers'} {abs(v - 100)}% less"),
                {80: 'Hitter friendly', 110: 'A little pitcher friendly', 120: 'Pitcher friendly'})),
        ("top_ratings", "Top ratings",
         "Keeps the best ratings rare in a long dynasty: how much of a gain above 85, or above 95 mph for a fastball, "
         "counts each spring. Ratings already that high aren't lowered.",
         Slider(10, 100, 5, 100, lambda v: f"{v}%",
                lambda v: ("every gain counts in full" if v == 100 else
                           f"an 85 who would gain 10 gains about {max(1, round(v / 10))}"),
                {50: 'A little rarer', 25: 'Rare', 10: 'Very rare'})),
        ("prog_fix_slips", "Rating slips",
         "Ratings are worked out again each spring, and rounding can take a point off one that should stay the same: "
         "85 and 90 fielders slide to 80 over a few seasons, and most fastballs lose a mph every year.",
         {"MVP 05 Default: ratings can slip a point": False,
          "Fixed: ratings hold": True}),
        ("prog_equal", "Your organization",
         "The game develops your players by stricter rules than the CPU clubs', so your hitters gain less and drop "
         "more each spring. Owner mode isn't changed.",
         {"MVP 05 Default: your players develop slower": False,
          "Same as the CPU clubs": True}),
        ("prog_playing_time", "Playing time's effect",
         "Players who barely played in the majors last season gain less and drop more each spring, every club alike. "
         "Full effect with none; gone at 200 plate appearances or 50 innings (79 and 20 in a 64-game season).",
         {"MVP 05 Default: doesn't count": False,
          "Last season's playing time counts": True}),
        ("retirement", "Retirement",
         "The chance a player retires in the off-season, by his age and star level, and lower the better he is for his "
         "age. By default, a 37-year-old 2-star has up to a 30% chance, and everyone has retired by 45.",
         Slider(25, 200, 25, 100, lambda v: f"{v}%",
                lambda v: f"a 37-year-old 2-star has up to a {min(100, round(30 * v / 100))}% chance",
                {25: 'Much later', 50: 'Later', 75: 'A little later', 125: 'A little earlier', 150: 'Earlier', 200: 'Much earlier'})),
        ("contract_prices", "Contract prices",
         "What players ask for in a new contract, free agents and your own players alike. By default, it comes from "
         "the player's ratings and what he's paid now.",
         Slider(50, 200, 5, 100, lambda v: f"{v}%",
                lambda v: f"a $4M asking price becomes ${4 * v / 100:.1f}M".replace(".0M", "M"),
                {50: 'Half', 75: 'Lower', 90: 'A little lower', 110: 'A little higher', 125: 'Higher', 150: 'Much higher', 200: 'Double'})),
        ("resign_chance", "Re-signing",
         "How often players re-sign with the CPU clubs when their contracts run out, and with yours when you leave it to "
         "the game. By default, an ordinary veteran agrees about half the time and a star almost every time.",
         Slider(70, 130, 5, 100, lambda v: f"{50 + v - 100}%",
                lambda v: f"a player who agreed 50% of the time agrees {50 + v - 100}%",
                {70: 'Much harder', 85: 'Harder', 115: 'Easier', 130: 'Much easier'})),
        ("rookie_quality", "Rookies",
         "The star levels of the rookies the game makes up each year. By default, each takes the star level of the "
         "player he replaces: about 60% are 1-stars and 1% are 5-stars.",
         {"Weaker: 66% 1-stars, 3% 4- or 5-stars": 3,
          "MVP 05 Default: about 60% 1-stars, 4% 4- or 5-stars": 0,
          "Better: 51% 1-stars, 7% 4- or 5-stars": 1,
          "Much better: 44% 1-stars, 10% 4- or 5-stars": 2}),
        ("rookie_pitches", "Rookies' pitches",
         "The circle changes, forkballs, knuckle curves, palmballs and slurves of the pitchers the game makes up break "
         "straight up, and their two-seamers run the wrong way. Only new rookies are changed.",
         {"MVP 05 Default: they break wrong": False,
          "Fixed: they break like real pitchers'": True}),
        ("energy_use", "Energy use",
         "How much energy players lose from playing. By default an everyday player loses only 1-3 a game and a "
         "catcher about 10, so few regulars ever tire enough to be rested. Needs the game's Energy Level Effect "
         "option on for the ratings to drop; resting happens either way.",
         Slider(50, 300, 25, 100, lambda v: f"{v}%",
                lambda v: f"an everyday player loses about {max(1, round(2 * v / 100))} a game, a catcher {round(10 * v / 100)}",
                {50: 'Less', 150: 'More', 200: 'Much more', 300: 'Most'}, least=10, most=500)),
        ("cpu_rest", "CPU resting",
         "Before each game the CPU clubs rest up to two tired regulars, more often the more tired they are (a player "
         "in the 30s sits 60% of the time). EA built in less resting late in the season and in the playoffs, but a "
         "slip in the game keeps the early-season rate all year.",
         {"MVP 05 Default: the same all season": 0,
          "Less late in the season, least in the playoffs": 1,
          "More rest": 2,
          "Never": 3}),
        ("cpu_rest_max", "CPU rests a game",
         "The most tired regulars a CPU club rests before one game, if its bench has players for their positions.",
         Slider(1, 6, 1, 2, lambda v: f"{v}", lambda v: f"up to {v} player{'s' if v > 1 else ''} a game",
                {1: 'Fewer', 3: 'More', 4: 'Many'})),
        ("injury_season", "Short-season injuries",
         "In a season shorter than 162 games, new injuries last the same share of the season: a 40-day injury is 16 "
         "days in a 64-game season. Suspensions aren't changed.",
         {"MVP 05 Default: same days in any season": False,
          "Scaled to the season": True}),
        ("dynasty_trainer", "Trainers",
         "A club's trainer changes how long its new injuries last: over 70 shorter, under 70 longer, by a random share "
         "up to 40%. Clubs whose trainer the game can't find count as 36. Dynasty only: owner mode keeps its trainers.",
         Slider(35, 100, 5, 35, lambda v: "Original" if v == 35 else f"{v}",
                lambda v: ("each club's trainer, as the game finds him" if v == 35 else
                           "trainers don't change how long injuries last" if v == 70 else
                           f"every club's trainer rated {v}: injuries up to {round(40 * (70 - v) / 34)}% longer"
                           if v < 70 else
                           f"every club's trainer rated {v}: injuries up to {round(40 * (v - 70) / 30)}% shorter"),
                {70: 'Off'}, least=40)),
        ("energy_recovery", "Energy recovery",
         "How much energy players get back on a day off (less after a game). Needs the game's Energy Level Effect "
         "option on.",
         Slider(5, 60, 5, 30, lambda v: f"+{v}",
                lambda v: f"players get back {v} energy on a day off",
                {15: 'Much slower', 20: 'Slower', 40: 'Faster', 50: 'Much faster'})),
        ("energy_tired", "Tired below",
         "The energy where players start to tire. The lower they go, the more they lose: up to 10 points of "
         "contact, power and speed, and 3 steps of fielding. Needs the game's Energy Level Effect option on.",
         Slider(20, 90, 10, 60, lambda v: f"{v}",
                lambda v: f"players start to tire below {v} energy",
                {40: 'Later', 50: 'A little later', 70: 'A little sooner', 80: 'Sooner'})),
        ("cpu_budget_growth", "CPU budgets",
         "How much every CPU club's budget goes up each spring. By default, $6M every year with no end, so Budgets "
         "hold the CPU clubs back less each season.",
         Slider(0, 60, 10, 60, lambda v: f"${v / 10:g}M" if v else "$0",
                lambda v: f"every CPU club's budget goes up ${v / 10:g}M each spring" if v else "CPU clubs' budgets stay the same",
                {0: 'No change', 30: 'Half'})),
        ("sim_hitting", "Sim hitting",
         "Contact and power in simulated games, to bring their batting averages down (.284 in a test dynasty; MLB "
         "hit .264 in 2005). Games you play aren't changed. (test)",
         Slider(80, 100, 1, 100, lambda v: f"{v}%",
                lambda v: f"contact and power at {v}% in simulated games",
                {90: 'Much lower', 94: 'Lower', 97: 'A little lower'})),
        ("sim_cpu_bonus_off", "CPU difficulty bonus",
         "On All-Star and MVP, CPU hitters get a bonus (+2% and +4%). In a simulated game both clubs are the CPU's, "
         "so it only adds hits. Games you play aren't changed.",
         {"MVP 05 Default: every game": False,
          "Not in simulated games": True}),
    ],
}


TWEAKS["Gameplay"] = [
    ("contact_effect", "Contact's effect",
     "How much a hitter's contact changes how well he meets the ball. By default, up to 15% better or worse than a "
     "hitter with 50 contact. Most big-leaguers are over 50, so more also means a few more hits.",
     Slider(0, 200, 10, 100, lambda v: f"{percent(15 * v / 100)}" if v else "Off",
            lambda v: f"100 contact meets the ball {percent(15 * v / 100)} better, 0 contact {percent(15 * v / 100)} worse" if v
            else "every hitter meets the ball the same", {0: 'Off', 50: 'Half', 200: 'Double'}, most=300)),
    ("power_effect", "Power's effect",
     "How much a hitter's power changes how hard he hits the ball. By default, up to 15% harder or softer than a hitter "
     "with 50 power. Most big-leaguers are over 50, so more also means a few more home runs.",
     Slider(0, 200, 10, 100, lambda v: f"{percent(15 * v / 100)}" if v else "Off",
            lambda v: f"100 power hits the ball {percent(15 * v / 100)} harder, 0 power {percent(15 * v / 100)} softer" if v
            else "every hitter hits the ball as hard", {0: 'Off', 50: 'Half', 200: 'Double'}, most=300)),
    ("zone_effect", "Hot and cold zones",
     "How much a pitch in a hitter's hot or cold zone changes how well he meets it. By default, up to 10% either way.",
     Slider(0, 300, 25, 100, lambda v: f"{percent(10 * v / 100)}" if v else "Off",
            lambda v: f"up to {percent(10 * v / 100)} better in his hottest zone, {percent(10 * v / 100)} worse in his coldest" if v
            else "hot and cold zones don't count", {0: 'Off', 50: 'Half', 200: 'Double', 300: 'Triple'})),
    ("pitch_pace", "CPU pitchers' pace",
     "How long a CPU pitcher waits before each pitch. By default, 1 to 2 seconds when you bat: longer for a new hitter "
     "or with runners on.",
     Slider(25, 200, 25, 100, lambda v: f"{v}%",
            lambda v: f"a CPU pitcher waits {v / 100:g} to {2 * v / 100:g} seconds",
            {25: 'Much faster', 50: 'Faster', 75: 'A little faster', 150: 'Slower', 200: 'Much slower'})),
    ("repeat_pitches", "Repeated pitches",
     "Throw the CPU too many alike and its hitters see the next one coming: 8 of your pitcher's last 11 the same type or "
     "in the same spot. Knuckleballs don't count as a type.",
     Slider(5, 12, 1, 8, lambda v: f"{v}" if v < 12 else "Never",
            lambda v: f"{v} of his last 11 alike and they're ready for it" if v < 12 else "the CPU never sees one coming",
            {5: 'Mix them up', 6: 'Stricter', 10: 'Looser', 12: 'Never'})),
    ("tired_injuries", "Tired pitchers' injuries",
     "How tired a pitcher has to be before he's in danger: under this energy, each pitch is about 200 times as likely to "
     "hurt him. How often pitchers get hurt is also set by the game's Pitcher Injury Frequency slider.",
     Slider(0, 50, 5, 20, lambda v: f"{v}%" if v else "Off",
            lambda v: f"pitchers are in danger under {v}% energy" if v else "tired pitchers are in no extra danger",
            {0: 'Off', 10: 'Later', 30: 'Sooner', 50: 'Much sooner'}, most=100)),
    ("blown_calls", "Blown calls",
     "How often the umpire misses a close play at a base and calls an out runner safe. Needs the game's Base Umpire "
     "Blown Calls option on.",
     Slider(0, 25, 1, 3, lambda v: f"{v}%",
            lambda v: f"{v} in 100 close plays are missed" if v else "the umpires never miss one",
            {0: 'Never', 10: 'Often', 25: 'One in four'}, most=100)),
    ("arguments", "Arguments",
     "How often a close call at a base starts an argument. A blown call always does.",
     Slider(0, 100, 5, 10, lambda v: f"{v}%",
            lambda v: f"{v} in 100 close calls are argued" if v else "only blown calls are argued",
            {0: 'Blown calls only', 50: 'Half the time', 100: 'Always'})),
]
GAMEPLAY_SECTIONS = (("Hitting", ("contact_effect", "power_effect", "zone_effect")),
                     ("Pitching", ("pitch_pace", "repeat_pitches", "tired_injuries")),
                     ("Umpires", ("blown_calls", "arguments")))

CHECK_DEFAULTS = {"player_full_detail": True, "award_full_season": True}  # on/off settings on by default (the others are off)

# The Dynasty Adjustments page's tabs, by key, in order
DYNASTY_SECTIONS = (
    ("Season", ("injury_length", "injury_season", "dynasty_trainer", "chemistry_effect", "award_full_season")),
    ("Rest", ("pitcher_recovery", "energy_use", "energy_recovery", "energy_tired", "cpu_rest", "cpu_rest_max")),
    ("Playing time", ("playing_time_hitters", "playing_time_pitchers", "playing_time_closers", "happiness_debug")),
    ("Development", ("dev_speed", "aging", "dev_balance", "top_ratings", "prog_fix_slips", "prog_equal", "prog_playing_time", "rookie_quality",
                     "rookie_pitches",                     "retirement")),
    ("Money", ("contract_prices", "resign_chance", "cpu_budget_growth")),
    ("Sim games", ("sim_hitting", "sim_cpu_bonus_off")),
)


def default_choice(choices, key=None):
    """The value of a setting's MVP 05 Default choice (the first, if none is named that); an on/off setting's is
    CHECK_DEFAULTS' (off if it isn't there)."""
    if isinstance(choices, Slider):
        return choices.default
    if all(isinstance(v, bool) for v in choices.values()):
        return CHECK_DEFAULTS.get(key, False)
    return next((v for k, v in choices.items() if k.startswith("MVP 05 Default")), list(choices.values())[0])


def slider_moves(spec, var, bar, box, line):
    """what moves a Slider's bar, its number box and the line under it together: (put(value), the bar's command, the
    box's when a number has been typed in it)"""
    busy = [False]

    def put(n):
        busy[0] = True  # (the bar calls its command when it's set: a value between its steps, or past its end, stays)
        try:
            bar.set(min(spec.hi, max(spec.lo, n)))
        finally:
            busy[0] = False
        box.set(spec.short(n))
        line.configure(text=spec.label(n))
        if var.get() != n:
            var.set(n)

    def moved(v):
        if not busy[0]:
            put(spec.snap(v))

    def typed(_=None):
        if box.get() == spec.short(var.get()):
            return
        n = spec.typed(box.get())
        put(var.get() if n is None else n)
    return put, moved, typed


# what a checkbox does, for the line that explains the setting the pointer is on (those that need more than their text)
CHECK_HELP = {
    "faster_rendering": ("Faster rendering", "Gets the menus' and stadium's graphics ready with your graphics driver "
                         "at startup, not mid-game, and waits less between draws. The first start takes longer."),
    "sharp_pixels": ("Low res pixels", "Draws the game at the Xbox video mode's size, each pixel a clean square. The "
                     "render scale isn't used."),
}


def tweak_controls(parent, items, saved, tk, ttk, row=0, width=58, about=None, on_change=None, custom=None):
    """The controls for a list of TWEAKS items, from row on in parent's grid: checkboxes, or a title, an
    explanation and a dropdown. With about (a function taking a title and a text), a dropdown is one row, its title
    beside it, and its explanation goes to about when the pointer or the keyboard is on it. Returns (values, load,
    next row): values() gives {key: value} to save, load(saved) sets them again from the settings. on_change() is
    called when the person changes one (not when load sets them), to save it there and then. custom: {key: (label
    (key, saved) -> the name of its 0 choice, open(key) -> a window to set it)}: picking that choice opens it."""
    custom = custom or {}
    controls = []  # (key, var, choices or None)
    loading = [False]

    def changed(*_):
        if on_change and not loading[0]:
            on_change()
    r = row
    for key, title, text, choices in items:
        if isinstance(choices, Slider):  # (only on pages that explain a setting where the pointer is)
            name = ttk.Label(parent, text=title)
            name.grid(row=r, column=0, sticky="w", pady=(3, 0))
            row_f = ttk.Frame(parent)
            row_f.grid(row=r, column=1, sticky="w", padx=(14, 0), pady=(3, 0))
            var = tk.IntVar(value=choices.default)
            box_v = tk.StringVar(value=choices.short(choices.default))
            wide = max(len(choices.short(v)) for v in range(choices.lo, choices.hi + 1))
            value_e = ttk.Entry(row_f, textvariable=box_v, width=max(7, wide + 1))
            # (the line under the bar: the choice it's on and what that does, changing as it slides)
            line = ttk.Label(parent, text=choices.label(choices.default), foreground="#555", font=("Segoe UI", 8))
            line.grid(row=r + 1, column=1, sticky="w", padx=(14, 0), pady=(0, 4))
            bar_ = ttk.Scale(row_f, from_=choices.lo, to=choices.hi, orient="horizontal", length=220)
            put, moved, typed = slider_moves(choices, var, bar_, box_v, line)
            bar_.configure(command=moved)
            for keys, d in ((("<Left>", "<Down>"), -1), (("<Right>", "<Up>"), 1)):
                for k_ in keys:
                    bar_.bind(k_, lambda _, d=d, var=var, spec=choices, put=put:
                              (put(spec.snap(var.get() + d * spec.step)), "break")[1])
            for k_ in ("<Return>", "<KP_Enter>", "<FocusOut>", "<Unmap>"):
                value_e.bind(k_, typed, add="+")
            value_e.bind("<FocusIn>", lambda _, e=value_e: e.after_idle(lambda: e.selection_range(0, "end")), add="+")
            bar_.pack(side="left")
            value_e.pack(side="left", padx=(10, 0))
            for w in (name, bar_, value_e, line):
                for event in ("<Enter>", "<FocusIn>"):
                    w.bind(event, lambda _, title=title, text=text: about(title, text), add="+")
            r += 2
            controls.append((key, var, (choices, put)))
            continue
        if choices is not None and about:
            name = ttk.Label(parent, text=title)
            name.grid(row=r, column=0, sticky="w", pady=3)
            var = tk.StringVar()
            box = ttk.Combobox(parent, textvariable=var, state="readonly", width=width)
            box.grid(row=r, column=1, sticky="w", padx=(14, 0), pady=3)
            for w in (name, box):
                for event in ("<Enter>", "<FocusIn>", "<<ComboboxSelected>>"):
                    w.bind(event, lambda _, title=title, text=text: about(title, text), add="+")
            r += 1
            controls.append((key, var, (dict(choices), box)))
            if key in custom:
                box.bind("<<ComboboxSelected>>", lambda _, key=key, var=var, ch=controls[-1][2][0]:
                         ch.get(var.get()) == 0 and custom[key][1](key), add="+")
            continue
        if choices is None:
            var = tk.BooleanVar()
            check = ttk.Checkbutton(parent, text=text, variable=var)
            check.grid(row=r, column=0, columnspan=3, sticky="w", pady=2)
            if about and key in CHECK_HELP:
                for event in ("<Enter>", "<FocusIn>"):
                    check.bind(event, lambda _, h=CHECK_HELP[key]: about(*h), add="+")
            r += 1
            controls.append((key, var, None))
            continue
        ttk.Label(parent, text=title, font=("Segoe UI", 9, "bold")).grid(row=r, column=0, columnspan=3, sticky="w",
                                                                       pady=(8 if r > row else 0, 0))
        ttk.Label(parent, wraplength=540, justify="left", text=text).grid(row=r + 1, column=0, columnspan=3,
                                                                          sticky="w", pady=(0, 3))
        var = tk.StringVar()
        box = ttk.Combobox(parent, textvariable=var, state="readonly", width=width)
        box.grid(row=r + 2, column=0, columnspan=3, sticky="w")
        r += 3
        controls.append((key, var, (dict(choices), box)))

    for _, var, _c in controls:
        var.trace_add("write", changed)

    saved_now = dict(saved)

    def load(saved):
        saved_now.clear()
        saved_now.update(saved)
        loading[0] = True
        try:
            _load(saved)
        finally:
            loading[0] = False

    def _load(saved):
        for key, var, c in controls:
            if c is None:
                var.set(saved.get(key, CHECK_DEFAULTS.get(key, False)) is True)
                continue
            if isinstance(c[0], Slider):
                spec, put = c
                v = saved.get(key, spec.default)
                put(spec.keep(v) if isinstance(v, int) and not isinstance(v, bool) else spec.default)
                continue
            choices, box = c
            if key in custom:  # (its custom choice named for what's set)
                for n_ in [n_ for n_, x in choices.items() if x == 0]:
                    del choices[n_]
                choices[custom[key][0](key, saved)] = 0
            first = default_choice(choices, key)
            v = saved.get(key, first)
            on_off = isinstance(first, bool)
            v = v if (isinstance(v, bool) if on_off else v in choices.values() if isinstance(first, str) else
                      isinstance(v, int) and not isinstance(v, bool)) else first
            name = next((k for k, x in choices.items() if x == v), None)
            if name is None:  # set by hand in the file
                name = f"Your own ({v})"
                choices[name] = v
            box.configure(values=list(choices))
            var.set(name)

    def values():
        out = {key: (var.get() if c is None else c[0].keep(var.get()) if isinstance(c[0], Slider) else
                     c[0].get(var.get(), default_choice(c[0], key)))
               for key, var, c in controls}
        for key in custom:  # (custom is saved by its window, with its numbers: not by picking it)
            if out.get(key) == 0 and saved_now.get(key) != 0:
                out.pop(key)
        return out

    load(saved)
    return values, load, r


def write_settings(root, changes, note, done="Saved. Restart the game if it's running."):
    """Settings save as they're changed (no Save button to forget): write them, and say so, or why not."""
    import settings as ST
    try:
        ST.write(root, changes)
    except OSError as e:
        note.configure(text=f"Couldn't save the settings: {e}", foreground="#a33")
        return False
    note.configure(text=done, foreground="#1a7f37")
    return True


def adjustments_tool(group, heading, about, sections=None, only=None, on_save=None):
    """A Tools page for one TWEAKS group, short enough to fit the Launcher: its settings on tabs (sections: (tab name,
    keys) in order; one list without), one row a setting, a title and a dropdown, all lined up; one place under them
    explains the setting the pointer is on; then MVP 05 Default. Saved as they're changed; used at the game's next
    start. only: other items in place of the group's (the Console Patcher's: what a console takes), saved for the
    console copy, on_save() called after each change."""
    tail = "" if only else " Changes save as you make them; the game uses them the next time it starts."
    said = ("Saved." if only else "Saved. Restart the game if it's running.")

    def build(frm, root, tk, ttk):
        import settings as ST
        frm.columnconfigure(0, weight=1)
        ttk.Label(frm, text=heading, font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(frm, foreground="#666", wraplength=600, justify="left", text=about + tail).grid(
            row=1, column=0, sticky="w", pady=(2, 8))
        items = {it[0]: it for it in only or TWEAKS[group]}
        groups = [(n, [items[k] for k in keys if k in items]) for n, keys in sections if any(k in items for k in keys)] \
            if sections else [(None, list(items.values()))]
        if sections:
            tabs = ttk.Notebook(frm)
            tabs.grid(row=2, column=0, sticky="we")
        what = ttk.Label(frm, text="", font=("Segoe UI", 9, "bold"))
        what.grid(row=4, column=0, sticky="w", pady=(10, 0))
        # (tall enough for the longest explanation, so the page doesn't move as the pointer does)
        why_box = ttk.Frame(frm, height=56)
        why_box.grid(row=5, column=0, sticky="we")
        why_box.grid_propagate(False)
        why_box.columnconfigure(0, weight=1)
        why = ttk.Label(why_box, text="", foreground="#444", wraplength=600, justify="left")
        why.grid(row=0, column=0, sticky="nw")
        bar = ttk.Frame(frm)
        bar.grid(row=6, column=0, sticky="we", pady=(8, 0))
        default_b = ttk.Button(bar, text="MVP 05 Default")
        default_b.pack(side="left")
        note = ttk.Label(bar, text="")
        note.pack(side="left", padx=(10, 0))

        def explain(title=None, text=None):
            what.configure(text=title or "")
            why.configure(text=text or "Point at a setting to see what it does and what the game does by default.")

        def custom_label(key, saved):
            """ "Custom: 4.0 / 3.0 / 2.0 / 1.0", once set"""
            import news05 as N_
            if key == "playing_time_hitters":
                v = [saved.get(k) for k in N_.PT_CUSTOM_HIT]
                return "Custom: bats " + " / ".join(f"{x / 100:.2f}"[:-1] if x % 10 == 0 else f"{x / 100:.2f}"
                                                    for x in v) + " a game" if all(v) else "Custom..."
            v = [saved.get(k) for k in N_.PT_CUSTOM_PIT]
            return f"Custom: Ace {v[0]} starts, reliever {v[3] + 1} innings" if all(v) else "Custom..."

        def save(done=said):
            write_settings(root, values(), note, done)
            if on_save:
                on_save()

        def custom_open(key):
            playing_time_window(frm, root, tk, ttk, key, lambda: (load(ST.read(root)), note.configure(
                text=said, foreground="#1a7f37"), on_save and on_save()),
                lambda: load(ST.read(root)))

        parts = []  # (values, load) of each tab

        def values():
            out = {}
            for v, _l in parts:
                out.update(v())
            return out

        def load(saved):
            for _v, l in parts:
                l(saved)

        saved = ST.read(root)
        for name, its in groups:
            page = ttk.Frame(tabs, padding=(12, 10)) if sections else ttk.Frame(frm)
            if sections:
                tabs.add(page, text=f"  {name}  ")
            else:
                page.grid(row=2, column=0, sticky="w")
            page.columnconfigure(0, minsize=190)  # (the titles' column the same width on every tab)
            v, l, _ = tweak_controls(page, its, saved, tk, ttk, width=56, about=explain,
                                     on_change=save,
                                     custom={k: (custom_label, custom_open)
                                             for k in ("playing_time_hitters", "playing_time_pitchers")})
            parts.append((v, l))
        if sections:
            tabs.bind("<<NotebookTabChanged>>", lambda _: explain(), add="+")
        explain()

        def defaults():
            load({})
            save("Back to MVP 05 Default." + ("" if only else " Restart the game if it's running."))

        default_b.configure(command=defaults)
        return lambda: (load(ST.read(root)), note.configure(text=""), explain())
    return build


def playing_time_window(parent, root, tk, ttk, key, saved_cb, cancel_cb):
    """Dynasty Adjustments' custom playing time: a hitter's four plate appearances a game, or a pitcher's four marks by
    his club's 40th game. Saved with the choice set to custom (0); news05.playing_time_marks and the game read them."""
    import settings as ST
    import news05 as N_
    hit = key == "playing_time_hitters"
    w = tk.Toplevel(parent.winfo_toplevel())
    w.title("Hitters' playing time" if hit else "Pitchers' playing time")
    w.transient(parent.winfo_toplevel())
    w.resizable(False, False)
    f = ttk.Frame(w, padding=14)
    f.pack(fill="both", expand=True)
    cfg = ST.read(root)
    if hit:
        keys, names = N_.PT_CUSTOM_HIT, ("Indispensable", "Everyday", "Situational", "Backup")
        now = [cfg.get(k, round(d * 100)) / 100 for k, d in zip(keys, N_.PA_MARKS)]
        about = ("How many times a hitter has to bat a game to be happy at each status. By default: 4.2, 3.5, "
                 "2.65 and 1.35. A starter bats about 4 times a game.")
        rng, step, fmt = (0.0, 6.0), 0.05, "%.2f"
    else:
        keys = N_.PT_CUSTOM_PIT
        names = ("Ace: starts in the rotation", "Starter: starts out of it", "Spot Starter: starts",
                 "Relief: more innings than")
        now = [cfg.get(k, t[2]) for k, t in zip(keys, N_.PT_MARKS)]
        about = ("What a pitcher needs by his club's 40th game (and as much again every 40 games). By default: "
                 "8, 7 and 3 starts, and more than 16 innings.")
        rng, step, fmt = (1, 60), 1, "%.0f"
    ttk.Label(f, text=about, wraplength=360, justify="left", foreground="#555").grid(row=0, column=0, columnspan=2,
                                                                                    sticky="w", pady=(0, 8))
    vars_ = []
    for i, (n, v) in enumerate(zip(names, now)):
        ttk.Label(f, text=n).grid(row=i + 1, column=0, sticky="w", pady=2)
        var = tk.StringVar(value=fmt % v)
        ttk.Spinbox(f, textvariable=var, from_=rng[0], to=rng[1], increment=step, format=fmt, width=7).grid(
            row=i + 1, column=1, sticky="w", padx=(12, 0))
        vars_.append(var)
    msg = ttk.Label(f, text="", foreground="#a33", wraplength=360)
    msg.grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))

    def save():
        try:
            vals = [float(v.get()) for v in vars_]
        except ValueError:
            return msg.configure(text="Give each as a number.")
        if any(not rng[0] < x <= rng[1] for x in vals):
            return msg.configure(text=f"Each is more than {rng[0]:g} and at most {rng[1]:g}.")
        if hit and vals != sorted(vals, reverse=True):
            return msg.configure(text="Each should be less than the one above it.")
        changes = {key: 0}
        changes.update({k: (round(x * 100) if hit else int(round(x))) for k, x in zip(keys, vals)})
        try:
            ST.write(root, changes)
        except OSError as e:
            return msg.configure(text=f"Couldn't save: {e}")
        w.destroy()
        saved_cb()

    def cancel():
        w.destroy()
        cancel_cb()
    bar = ttk.Frame(f)
    bar.grid(row=7, column=0, columnspan=2, sticky="e", pady=(10, 0))
    ttk.Button(bar, text="Cancel", command=cancel).pack(side="right")
    ttk.Button(bar, text="Save", command=save).pack(side="right", padx=(0, 6))
    w.protocol("WM_DELETE_WINDOW", cancel)
    w.grab_set()


def explain_line(f, tk, ttk):
    """(its frame, to be placed under a page's settings, about(title, text)): one place that explains the setting the
    pointer is on, two lines tall"""
    box = ttk.Frame(f, height=38, width=560)
    box.grid_propagate(False)
    line = ttk.Label(box, wraplength=550, justify="left", foreground="#444",
                     text="Point at a setting to see what it does.")
    line.grid(row=0, column=0, sticky="nw")
    return box, lambda title, text: line.configure(text=f"{title}: {text}")


def tweaks_page(f, root, tk, ttk, group, say, row=0, saved=None, about=None, width=52):
    """The Settings tab's settings in TWEAKS[group], from row on in its page f. Saved as they're changed; used at the
    game's next start. say: the Settings tab's line (write_settings' note). about: the page's explain_line, or None for
    one under these. Returns (defaults(), the next row)."""
    import settings as ST

    def save(done="Saved. Restart the game if it's running."):
        write_settings(root, values(), say, done)
        if saved:  # (the render scale's line, which says what these do to it)
            saved()

    box = None
    if about is None:
        box, about = explain_line(f, tk, ttk)
    values, load, r = tweak_controls(f, TWEAKS[group], ST.read(root), tk, ttk, row=row, on_change=save, width=width,
                                     about=about)
    if box:
        box.grid(row=r, column=0, columnspan=3, sticky="we", pady=(8, 0))
        r += 1

    def defaults():
        load({})
        save("Back to MVP 05 Default. Restart the game if it's running.")
    return defaults, r


def settings_tab(tabs, root, tk, ttk):
    """The Settings tab, on pages: Display, Graphics, Audio, and Shortcuts & Updates. Everything the game reads is in
    mvp05-settings.toml, saved as it's changed; the game reads it when it starts."""
    import settings as ST

    outer = ttk.Frame(tabs, padding=12)
    tabs.add(outer, text="Settings")
    outer.columnconfigure(0, weight=1)
    # (this line says what was saved, too: no line of its own under the pages, so the window stays short)
    note = ttk.Label(outer, foreground="#666", wraplength=600, justify="left", text=(
        "Changes save as you make them and take effect the next time the game starts."))
    note.grid(row=0, column=0, sticky="w", pady=(0, 6))
    pages = ttk.Notebook(outer)
    pages.grid(row=1, column=0, sticky="nwe")
    frm, gfx, aud, more_f = (ttk.Frame(pages, padding=10) for _ in range(4))
    for page, name in ((frm, "Display"), (gfx, "Graphics"), (aud, "Audio"), (more_f, "Shortcuts & Updates")):
        pages.add(page, text=name)
    mode = tk.StringVar()
    aspect = tk.StringVar()
    res = tk.StringVar()
    scale = tk.StringVar()
    fps = tk.StringVar()
    aniso = tk.StringVar()
    vsync = tk.BooleanVar()
    low_latency = tk.BooleanVar()
    video = tk.StringVar()
    desk = desktop_resolution()
    # The game plays widescreen when the resolution is 3:2 or wider (app::Widescreen), else 4:3, with black bars at
    # the sides of a wider screen. So the aspect ratio is picked here and the resolutions follow it.
    # The ultrawide ones are widescreen with more of the field at the sides (ultrawide), at a resolution twice as wide
    # as tall or more; without it, a screen that wide has the 16:9 picture between black bars. The game draws any width,
    # so a resolution goes with the ultrawide shape nearest its own.
    WIDE, NARROW = "Widescreen (16:9)", "Standard (4:3)"
    ULTRAS = {"Ultrawide (21:9)": (64 / 27, ["2560 x 1080", "3440 x 1440", "5120 x 2160"]),
              "Ultrawide (24:10)": (12 / 5, ["3456 x 1440", "3840 x 1600"]),
              "Ultrawide (24:9)": (8 / 3, ["2880 x 1080", "3840 x 1440"]),
              "Super ultrawide (32:9)": (32 / 9, ["3840 x 1080", "5120 x 1440"]),
              "Triple screen (16:3)": (16 / 3, ["5760 x 1080", "7680 x 1440"])}
    by_size = {tuple(int(n) for n in r.split(" x ")): name for name, (_, rs) in ULTRAS.items() for r in rs}

    def ultra_shape(w, h):
        """the ultrawide aspect ratio a resolution goes with, or None when it isn't that wide"""
        if w < h * 2:
            return None
        return by_size.get((w, h)) or min(ULTRAS, key=lambda name: abs(ULTRAS[name][0] - w / h))
    desk_shape = ultra_shape(*desk) if desk else None
    # the less usual ones are listed when More ratios is ticked, or when one is this screen's
    EXTRAS = [n for n in ("Ultrawide (24:10)", "Ultrawide (24:9)", "Super ultrawide (32:9)",
                           "Triple screen (16:3)") if n != desk_shape]
    more = tk.BooleanVar(value=False)

    def shapes():
        return [WIDE, *(n for n in ULTRAS if more.get() or n not in EXTRAS), NARROW]
    current = f"Current desktop resolution ({desk[0]} x {desk[1]})" if desk else "Current desktop resolution"
    fit43 = f"Fit to your screen ({desk[1] * 4 // 3} x {desk[1]})" if desk else None
    # (a 4:3 screen's own resolution isn't widescreen: not offered there)
    lists = {WIDE: ([current] if not desk or desk[0] * 2 >= desk[1] * 3 else []) + ["1280 x 720", "1600 x 900", "1920 x 1080", "2560 x 1440", "3840 x 2160"],
             **{name: ([current] if name == desk_shape else []) + rs for name, (_, rs) in ULTRAS.items()},
             NARROW: ([fit43] if fit43 else []) + ["640 x 480", "800 x 600", "1024 x 768", "1280 x 960", "1440 x 1080",
                                                   "1600 x 1200", "1920 x 1440", "2880 x 2160"]}
    fps_names = {"30": 30, "60 (default)": 60, "Unlimited": 0}
    # the game's xbox_720p and tv_480p, one choice of three (720p is widescreen only: not listed in 4:3)
    P720, P480, TV480 = "720p (default)", "480p", "480p TV"

    def videos():
        return [P480, TV480] if aspect.get() == NARROW else [P720, P480, TV480]
    aniso_names = {"Off (as on Xbox)": 0, "2x": 2, "4x": 4, "8x": 8, "16x": 16}
    res_box = ttk.Combobox(frm, textvariable=res, values=lists[WIDE], width=34)
    rows = [
        ("Display mode", ttk.Combobox(frm, textvariable=mode, values=["Windowed", "Borderless", "Fullscreen"],
                                      state="readonly", width=34)),
        ("Aspect ratio", ttk.Combobox(frm, textvariable=aspect, values=shapes(), state="readonly", width=34)),
        ("Resolution", res_box),
        ("Frame rate cap", ttk.Combobox(frm, textvariable=fps, values=list(fps_names), state="readonly", width=34)),
        ("Xbox video mode", ttk.Combobox(frm, textvariable=video, values=[P720, P480, TV480], state="readonly",
                                         width=34)),
        ("Render scale (%)", ttk.Spinbox(frm, textvariable=scale, from_=25, to=200, increment=25, width=34)),
        ("Texture filtering", ttk.Combobox(frm, textvariable=aniso, values=list(aniso_names), state="readonly",
                                           width=34)),
    ]
    video_box, scale_box = rows[4][1], rows[5][1]
    help_box, about = explain_line(frm, tk, ttk)
    helps = {"Display mode": "Borderless fills the screen too, and is easier to switch away from.",
             "Aspect ratio": "Ultrawide shows more of the field at the sides. 4:3 has black bars there.",
             "Resolution": "The size of the picture on your screen.",
             "Frame rate cap": "MVP 05 runs at 60.",
             "Xbox video mode": "What the game thinks it's plugged into; your resolution stays the same. 480p TV is for "
                                "a TV or CRT: it switches your screen to 480p, fullscreen, with a 4:3 picture.",
             "Render scale (%)": "100 draws at your resolution. Higher is sharper; lower is faster.",
             "Texture filtering": "Keeps the grass and dirt sharp into the distance. 16x is fine on most PCs."}

    def explain(widget, title, text):
        for event in ("<Enter>", "<FocusIn>"):
            widget.bind(event, lambda _: about(title, text), add="+")
    for i, (label, widget) in enumerate(rows):
        name = ttk.Label(frm, text=label)
        name.grid(row=2 + i, column=0, sticky="w", pady=2)
        widget.grid(row=2 + i, column=1, sticky="w", padx=(14, 0), pady=2)
        for w_ in (name, widget):
            explain(w_, label, helps[label])
    ttk.Label(frm, text="(or type your own, width x height)", foreground="#666").grid(
        row=4, column=2, sticky="w", padx=8)
    shape_f = ttk.Frame(frm)
    shape_f.grid(row=3, column=2, sticky="w", padx=8)
    ttk.Checkbutton(shape_f, text="More ratios", variable=more, command=lambda: more_changed()).pack(side="left")
    shape_lbl = ttk.Label(shape_f, text="", foreground="#666")
    shape_lbl.pack(side="left", padx=(10, 0))
    sync_f = ttk.Frame(frm)
    sync_f.grid(row=5, column=2, sticky="w", padx=8)
    for text_, var_, help_ in (
            ("VSync", vsync, "Stops the picture from tearing."),
            ("Low latency", low_latency, "Less delay between a button and the screen. Turn it off if the game "
                                         "stutters.")):
        b_ = ttk.Checkbutton(sync_f, text=text_, variable=var_)
        b_.pack(side="left", padx=(0, 10))
        explain(b_, text_, help_)
    video_lbl = ttk.Label(frm, text="", foreground="#8a5a00", wraplength=270, justify="left")
    video_lbl.grid(row=6, column=2, sticky="w", padx=8)
    # (low res pixels draws at the console's size, and FSR picks its own: the render scale does nothing then, so say so)
    sharp_lbl = ttk.Label(frm, text="", foreground="#8a5a00", wraplength=260, justify="left")
    sharp_lbl.grid(row=7, column=2, sticky="w", padx=8)

    def sharp_note():
        now = ST.read(root)
        sharp_lbl.configure(text="Not used: Low res pixels is on" if now.get("sharp_pixels") is True else
                            "Not used: AMD FSR 1 is on" if now.get("fsr1", "off") != "off" else
                            "At least 150%: Anti-aliasing is on High"
                            if now.get("anti_aliasing") == "high" else
                            "200%: Anti-aliasing is on Ultra"
                            if now.get("anti_aliasing") == "ultra" else "")
    frm.bind("<Map>", lambda _: sharp_note(), add="+")  # (back on the tab: as it is now)
    # (Unlock everything isn't on this tab: it's in the settings file, unlock_all, and left as it is here)

    def name_of(d, v):
        return next((k for k, x in d.items() if x == v), str(v))

    def parse_res(text):
        """(w, h), (0, 0) for the desktop's own, or None."""
        if text.startswith("Current desktop"):
            return 0, 0
        if text.startswith("Fit to your screen"):
            text = text[text.index("(") + 1:text.index(")")]
        try:
            w, h = (int(x) for x in text.lower().replace("×", "x").split("x"))
        except ValueError:
            return None
        return (w, h) if 320 <= w <= 16384 and 240 <= h <= 16384 else None

    def is_wide(w, h):
        if not (w and h):
            w, h = desk or (16, 9)
        return w * 2 >= h * 3

    def fits(w, h, shape):
        """a resolution (0 x 0 the desktop's) goes with an aspect ratio"""
        if not (w and h):
            w, h = desk or (16, 9)
        return ultra_shape(w, h) == shape if shape in ULTRAS else is_wide(w, h) == (shape == WIDE)

    def shape_note():
        shape_lbl.configure(text="Menus stay 16:9" if aspect.get() in ULTRAS else "")

    wide_720 = [True]  # 720p as it was in 16:9, for switching back

    def video_note():
        video_box.configure(values=videos())
        video_lbl.configure(text="In place of the first three settings" if video.get() == TV480 else "")
    warn = [""]  # (a note shape_changed has for the person, said with "Saved")

    def shape_changed(_=None):
        narrow = aspect.get() == NARROW
        res_box.configure(values=lists[aspect.get()])
        shape_note()
        r = parse_res(res.get())
        if r is None or not fits(*r, aspect.get()):  # the resolution isn't the new aspect ratio: the first that is
            res.set(lists[aspect.get()][0])
        # 720p is widescreen only: 480p in 4:3, back as it was in 16:9
        if video.get() != TV480:
            if narrow and video.get() == P720:
                video.set(P480)
            elif not narrow:
                video.set(P720 if wide_720[0] else P480)
        video_note()
        if narrow and mode.get() == "Fullscreen":
            warn[0] = ("4:3 plays with black bars at the sides. Display mode is now Borderless: fullscreen would "
                       "switch your screen to a 4:3 mode, which many screens stretch. ")
            mode.set("Borderless")
        if aspect.get() in ULTRAS and aspect.get() != desk_shape and mode.get() != "Windowed":
            warn[0] = "Your screen isn't this shape, so it plays in a window: Display mode is now Windowed. "
            mode.set("Windowed")

    rows[1][1].bind("<<ComboboxSelected>>", shape_changed, add="+")

    def video_changed(_=None):
        """720p or 480p picked by hand in widescreen: kept for coming back from 4:3"""
        if video.get() != TV480 and aspect.get() != NARROW:
            wide_720[0] = video.get() == P720
        video_note()

    def more_changed():
        """More ratios ticked or not: the list with or without them (one of them in use then goes back to 16:9)"""
        rows[1][1].configure(values=shapes())
        if aspect.get() not in shapes():
            aspect.set(WIDE)
            shape_changed()

    def load():
        loading[0] = True
        try:
            _load()
        finally:
            loading[0] = False

    def _load():
        s = dict(ST.DEFAULTS)
        s.update(ST.read(root))
        sharp_note()
        mode.set(str(s["display_mode"]).capitalize())
        w, h = (n if type(n) is int else 0 for n in (s.get("width"), s.get("height")))  # (0: the desktop's)
        aspect.set(NARROW if not is_wide(w, h) else (
                   s.get("ultrawide") is True and ultra_shape(*((w, h) if w and h else desk or (16, 9)))) or WIDE)
        if aspect.get() in EXTRAS:
            more.set(True)
        rows[1][1].configure(values=shapes())
        shape_note()
        res_box.configure(values=lists[aspect.get()])
        if not (w and h):
            res.set(current)
        elif fit43 and desk and (w, h) == (desk[1] * 4 // 3, desk[1]):
            res.set(fit43)
        else:
            res.set(f"{w} x {h}")
        scale.set(str(s["render_percent"]))
        fps.set(name_of(fps_names, s["fps_cap"]))
        aniso.set(name_of(aniso_names, s["anisotropic_filtering"]))
        vsync.set(bool(s["vsync"]))
        low_latency.set(bool(s.get("low_latency", False)))
        wide_720[0] = bool(s["xbox_720p"]) if aspect.get() != NARROW else True
        video.set(TV480 if s.get("tv_480p") is True else P720 if wide_720[0] and aspect.get() != NARROW else P480)
        video_note()

    def save(quiet=False):
        """quiet: while typing a resolution or a scale, say nothing of one that isn't finished yet"""
        pending[0] = None
        r = parse_res(res.get())
        try:
            sc = int(scale.get())
            assert r is not None and 10 <= sc <= 400
        except (ValueError, AssertionError):
            if quiet:
                bad[0] = True
                return
            note.configure(text="Not saved: the resolution is width x height (like 1920 x 1080), and the render scale a "
                                "percentage (100 is the resolution itself).", foreground="#a33")
            return
        w, h = r
        if not fits(w, h, aspect.get()):
            if quiet:
                bad[0] = True
                return
            if not (w and h):  # the desktop's
                w, h = desk or (16, 9)
            is_ = ultra_shape(w, h) or (WIDE if is_wide(w, h) else NARROW)
            note.configure(text=f"Not saved: {w} x {h} is {is_}: pick that aspect ratio" + (
                " (tick More ratios)" if is_ not in shapes() else "") + ", or another resolution.", foreground="#a33")
            return
        try:
            fp = fps_names[fps.get()] if fps.get() in fps_names else int(fps.get())
            an = aniso_names[aniso.get()] if aniso.get() in aniso_names else int(aniso.get().rstrip("x"))
        except ValueError:  # typed into the settings file by hand, and not a number
            note.configure(text="Not saved: pick a frame rate cap and a texture filtering level from their lists.",
                           foreground="#a33")
            return
        said, warn[0], bad[0] = warn[0], "", False
        write_settings(root, {"display_mode": mode.get().lower(), "width": w, "height": h, "render_percent": sc,
                              "fps_cap": fp, "vsync": vsync.get(), "low_latency": low_latency.get(),
                              "anisotropic_filtering": an, "xbox_720p": wide_720[0] and aspect.get() != NARROW,
                              "tv_480p": video.get() == TV480,
                              "ultrawide": aspect.get() in ULTRAS},
                       note, said + "Saved. Restart the game if it's running.")
        if said:
            note.configure(foreground="#8a5a00")

    def defaults():
        more_back()  # (anti-aliasing and FSR)
        ours = {k: v for k, v in ST.DEFAULTS.items() if k != "unlock_all"}  # (not on this page)
        if write_settings(root, ours, note, "Back to the defaults (fullscreen at your desktop's "
                                                         "resolution). Restart the game if it's running."):
            load()

    # saved as they're changed: a pick or a tick at once (after shape_changed has had its say), typing once it stops
    loading = [False]
    pending = [None]
    bad = [False]  # (typed, and not right yet: said when the person leaves the box)

    def changed(*_, typing=False):
        if loading[0]:
            return
        if pending[0]:
            frm.after_cancel(pending[0])
        pending[0] = frm.after(700 if typing else 1, lambda: save(quiet=typing))

    video.trace_add("write", lambda *_: loading[0] or video_changed())
    for v in (mode, aspect, fps, aniso, vsync, low_latency, video):
        v.trace_add("write", changed)
    for v in (res, scale):
        v.trace_add("write", lambda *_: changed(typing=True))
    for wdg in (res_box, scale_box):  # (leaving the box, or Enter: said now, even if it isn't right)
        wdg.bind("<FocusOut>", lambda _: (pending[0] or bad[0]) and changed(), add="+")
        wdg.bind("<Return>", lambda _: changed(), add="+")
    res_box.bind("<<ComboboxSelected>>", lambda _: changed(), add="+")

    # desktop shortcuts, only when asked for
    import shortcuts as SC
    # shortcuts and updates side by side, on their own page
    lower = ttk.Frame(more_f)
    lower.grid(row=0, column=0, sticky="nwe")
    lower.columnconfigure(0, weight=1)
    lower.columnconfigure(2, weight=1)
    scf = ttk.Frame(lower)
    scf.grid(row=0, column=0, sticky="nw")
    ttk.Separator(lower, orient="vertical").grid(row=0, column=1, sticky="ns", padx=14)
    upf = ttk.Frame(lower)
    upf.grid(row=0, column=2, sticky="nw")
    ttk.Label(scf, text="Shortcuts", font=("Segoe UI", 10, "bold")).grid(
        row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
    sc_rows = [(SC.GAME_NAME, lambda: os.path.join(root, "MVP05.exe"), "the game"),
               (SC.TOOLS_NAME, SC.tools_exe, "this Launcher")]
    sc_buttons = {}

    def sc_refresh():
        for name, target, _ in sc_rows:
            b, lbl = sc_buttons[name]
            if os.name != "nt" or not target() or not os.path.isfile(target()):
                b.configure(text="Create", state="disabled")
                lbl.configure(text=f"{name}: " + ("Windows only" if os.name != "nt" else
                                                  "only from the Launcher's .exe" if not target() else
                                                  "MVP05.exe isn't here"), foreground="#777")
            elif SC.exists(name):
                b.configure(text="Remove", state="normal")
                lbl.configure(text=f"{name}: on your desktop", foreground="#1a7f37")
            else:
                b.configure(text="Create", state="normal")
                lbl.configure(text=f"{name}: not on your desktop", foreground="#555")

    def sc_toggle(name, target, what):
        try:
            if SC.exists(name):
                SC.remove(name)
            else:
                import title_icon
                SC.create(name, target(), os.path.join(root, title_icon.ICO),
                          f"Opens {what}")
        except OSError as e:
            note.configure(text=f"Couldn't change the shortcut: {e}", foreground="#a33")
        sc_refresh()

    for i, (name, target, what) in enumerate(sc_rows):
        b = ttk.Button(scf, width=8, command=lambda n=name, t=target, w_=what: sc_toggle(n, t, w_))
        b.grid(row=1 + i, column=0, sticky="w", pady=2)
        lbl = ttk.Label(scf)
        lbl.grid(row=1 + i, column=1, sticky="w", padx=(8, 0))
        sc_buttons[name] = (b, lbl)
    sc_refresh()

    # Steam: the game as a non-Steam game, with artwork; under Proton, set to Proton and the adapter's launch option
    import steam as STM
    st_btn = ttk.Button(scf, width=8)
    st_btn.grid(row=1 + len(sc_rows), column=0, sticky="w", pady=2)
    st_lbl = ttk.Label(scf, wraplength=300, justify="left")
    st_lbl.grid(row=1 + len(sc_rows), column=1, sticky="w", padx=(8, 0))

    def st_refresh():
        try:
            have, total = STM.status(root)
        except Exception:
            have, total = 0, 0
        if not total:
            st_btn.configure(text="Add", state="disabled")
            st_lbl.configure(text="Steam: not found here", foreground="#777")
        elif have:
            st_btn.configure(text="Remove", state="normal")
            st_lbl.configure(text="Steam: in your library", foreground="#1a7f37")
        else:
            st_btn.configure(text="Add", state="normal")
            st_lbl.configure(text="Steam: add the game to your library", foreground="#555")

    def st_toggle():
        if STM.steam_running():
            note.configure(text="Close Steam first (Steam > Exit), then try again: Steam rewrites its list of games "
                                "when it closes.", foreground="#8a5a00")
            return
        try:
            if STM.status(root)[0]:
                STM.remove(root)
                note.configure(text="Taken out of Steam.", foreground="#1a7f37")
            else:
                import title_icon
                title_icon.ensure(root)
                STM.add(root)
                note.configure(text="Added to Steam, with its artwork" + (
                    ", set to run with Proton and the GameCube adapter's launch option" if STM.on_linux() else "") +
                    ". Start Steam to see it.", foreground="#1a7f37")
        except Exception as e:
            note.configure(text=f"Couldn't change Steam's library: {e}", foreground="#a33")
        st_refresh()

    st_btn.configure(command=st_toggle)
    st_refresh()
    updates_section(upf, root, tk, ttk, 0)

    more_back, r = tweaks_page(frm, root, tk, ttk, "Display", note, row=2 + len(rows), saved=sharp_note, about=about,
                               width=34)
    help_box.grid(row=r, column=0, columnspan=3, sticky="we", pady=(8, 0))
    ttk.Button(frm, text="Defaults", command=defaults).grid(row=r + 1, column=0, sticky="w", pady=(8, 0))
    gfx_back, r = tweaks_page(gfx, root, tk, ttk, "Graphics", note)
    ttk.Button(gfx, text="MVP 05 Default", command=gfx_back).grid(row=r, column=0, sticky="w", pady=(8, 0))
    aud_back, r = tweaks_page(aud, root, tk, ttk, "Audio", note)
    ttk.Button(aud, text="MVP 05 Default", command=aud_back).grid(row=r, column=0, sticky="w", pady=(8, 0))
    ttk.Button(more_f, text="Open the settings file", command=lambda: os.startfile(os.path.join(root, ST.FILE))
               if os.name == "nt" else None).grid(row=1, column=0, sticky="w", pady=(18, 0))
    load()


SCHEDULE_KINDS = {"original": "default, MVP 2005 disc", "mvp2004": "from the MVP 2004 disc",
                  "custom": "made for MVP05-Plus", "shuffled": "MVP 2005 disc", "imported": "imported by you",
                  "made": "created by you"}


def schedule_label(e):
    """a schedule in a list: its name and where it's from (the Schedule tab, the Console Patcher)"""
    return f"{e['name']}  ({SCHEDULE_KINDS.get(e['kind'], e['kind'])})"


def import_a_schedule(frm, root, wrong):
    """Import a schedule: its file and a name asked for, added to the list (the game's own isn't changed). Its entry,
    or None (wrong(why) if it can't be)"""
    from tkinter import filedialog, simpledialog
    import schedules as SCH
    paths = filedialog.askopenfilenames(parent=frm, title="A schedule.big, mlb162 .dat files, or a zip", filetypes=[
        ("MVP 2005 schedules", "*.big *.dat *.zip"), ("All files", "*.*")])
    if not paths:
        return None
    try:
        games = SCH.check_season(SCH.read_schedule_files(list(paths)))
        name = simpledialog.askstring("Import a schedule", f"{games} games a team. A name for it:",
                                      initialvalue=f"{games} games", parent=frm)
        return SCH.import_schedule(root, list(paths), name) if name else None
    except (SCH.ScheduleError, OSError) as e:
        wrong(e)
        return None


def schedule_tab(tabs, root, tk, ttk):
    """The season schedule the game uses: its own 162 games, MVP 2004's shorter ones, ones made for Plus, or one you
    imported from any version of MVP 2005."""
    import schedules as SCH
    import settings as ST
    from tkinter import messagebox

    frm = ttk.Frame(tabs, padding=12)
    tabs.add(frm, text="Schedule")
    ttk.Label(frm, text="Season Schedule", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
    ttk.Label(frm, foreground="#666", wraplength=560, justify="left", text=(
        "A new schedule starts with the next season, when spring training ends. A shorter season ends on its own and "
        "goes on to the playoffs.")).grid(
        row=1, column=0, sticky="w", pady=(0, 8))
    have = ttk.Label(frm, font=("Segoe UI", 9, "bold"))
    have.grid(row=2, column=0, sticky="w", pady=(0, 6))
    cat, label, by_label = [], {}, {}
    pick = tk.StringVar()
    box = ttk.Combobox(frm, state="readonly", width=58)
    box.grid(row=3, column=0, sticky="w")

    def load_catalog():
        cat[:] = SCH.catalog(root)
        label.clear()
        label.update({e["id"]: schedule_label(e) for e in cat})
        by_label.clear()
        by_label.update({v: k for k, v in label.items()})
        box.configure(values=[label[e["id"]] for e in cat])
    load_catalog()
    blurb = ttk.Label(frm, foreground="#555", wraplength=560, justify="left")
    blurb.grid(row=4, column=0, sticky="w", pady=(4, 0))

    def shown(*_):
        sid = by_label.get(box.get())
        e = next((x for x in cat if x["id"] == sid), None)
        pick.set(sid or "")
        # an imported schedule has no blurb: its name and "(imported by you)" say what it is
        blurb.configure(text=(e.get("short") or e.get("about", "")) if e and e.get("kind") != "imported" else "")
        remove.configure(state="normal" if e and e.get("kind") in ("imported", "made") else "disabled")
        share.configure(state="normal" if e and e.get("folder") and e.get("kind") in ("imported", "made", "custom")
                        else "disabled")
    box.bind("<<ComboboxSelected>>", shown)
    buttons = ttk.Frame(frm)
    buttons.grid(row=5, column=0, sticky="we", pady=(10, 0))
    use = ttk.Button(buttons, text="Use this schedule")
    use.pack(side="left")
    remove = ttk.Button(buttons, text="Remove", state="disabled")
    remove.pack(side="right")
    share = ttk.Button(buttons, text="Export\u2026", state="disabled")
    share.pack(side="right", padx=(6, 0))
    add = ttk.Button(buttons, text="Import a schedule\u2026")
    add.pack(side="right", padx=6)
    make = ttk.Button(buttons, text="Create a schedule\u2026")
    make.pack(side="right")
    ttk.Label(frm, foreground="#777", wraplength=560, justify="left", text=(
        "Create a schedule: any length, with your choice of interleague and All-Star host, a different season each "
        "dynasty year. Import a schedule: a schedule.big, or its mlb162_1/2/3.dat files, from any version of MVP 2005 "
        "(Xbox, PS2, GameCube or PC: the schedules are the same everywhere), or a zip from Export.")).grid(
        row=7, column=0, sticky="w", pady=(14, 0))
    note = ttk.Label(frm, wraplength=560, justify="left")
    note.grid(row=6, column=0, sticky="w", pady=(6, 0))

    def refresh(*_):
        now = SCH.current(root)
        names = {e["id"]: e["name"] for e in cat}
        if now:
            have.configure(text=f"Your game has: {names.get(now, now)}" +
                                (" (the original)" if now == SCH.ORIGINAL else ""))
            if not pick.get() and now in label:
                box.set(label[now])
                shown()
        elif SCH.find_big(root):
            have.configure(text="Your game has another schedule (changed outside the Launcher).")
        else:
            have.configure(text="Install the Xbox game first (the Play tab).")
    refresh()
    if not pick.get() and SCH.ORIGINAL in label:  # nothing installed yet: the game's to start with
        box.set(label[SCH.ORIGINAL])
        shown()
    frm.bind("<Map>", refresh)

    def go():
        sid = pick.get()
        if not sid:
            return
        import updater
        if updater.game_running():
            note.configure(text="Quit MVP05 first: the game reads the schedule while it runs.", foreground="#a33")
            return
        try:
            games = SCH.apply(root, sid)
        except (SCH.ScheduleError, OSError) as e:
            note.configure(text=f"Not changed: {e}", foreground="#a33")
            return
        ST.write(root, {"season_games": games})  # the season's length: the game ends a short season by it
        note.configure(foreground="#1a7f37", text=(
            f"Done: new seasons play {games} games." + (" The Launcher deals a new shuffle every time it starts "
            "the game." if sid == SCH.SHUFFLED else "")))
        refresh()
    use.configure(command=go)

    def do_import():
        e = import_a_schedule(frm, root, lambda t: note.configure(text=f"Not imported: {t}", foreground="#a33"))
        if not e:
            return
        load_catalog()
        box.set(label[e["id"]])
        shown()
        note.configure(text=f"Imported \"{e['name']}\". Use this schedule to put it in the game.",
                       foreground="#1a7f37")

    def do_remove():
        sid = pick.get()
        e = next((x for x in cat if x["id"] == sid), None)
        if not e or e.get("kind") not in ("imported", "made"):
            return
        if SCH.current(root) == sid:
            note.configure(text="That's the schedule your game has: use another one first, then remove it.",
                           foreground="#a33")
            return
        if not messagebox.askyesno("Remove the schedule", f"Remove \"{e['name']}\" from the list?", parent=frm):
            return
        SCH.remove_imported(root, sid)
        load_catalog()
        pick.set("")
        box.set(label[SCH.ORIGINAL])
        shown()
        note.configure(text=f"Removed \"{e['name']}\".", foreground="#555")
    def do_export():
        from tkinter import filedialog
        e = next((x for x in cat if x["id"] == pick.get()), None)
        if not e:
            return
        dest = filedialog.asksaveasfilename(parent=frm, title=f"Export \"{e['name']}\"", defaultextension=".zip",
                                            initialfile=re.sub(r'[\\/:*?"<>|]', "-", e["name"]) +
                                            " (MVP05-Plus schedule).zip",
                                            filetypes=[("Zip files", "*.zip")])
        if not dest:
            return
        try:
            games = SCH.export_zip(e, dest)
        except (SCH.ScheduleError, OSError) as err:
            note.configure(text=f"Not exported: {err}", foreground="#a33")
            return
        note.configure(text=f"Exported \"{e['name']}\" ({games} games a team) to {os.path.basename(dest)}. Anyone "
                            "with MVP05-Plus can bring it in with Import a schedule.", foreground="#1a7f37")
    add.configure(command=do_import)
    remove.configure(command=do_remove)
    share.configure(command=do_export)

    def saved(e):
        load_catalog()
        box.set(label[e["id"]])
        shown()
        note.configure(text=f"Saved \"{e['name']}\". Use this schedule to put it in the game.", foreground="#1a7f37")
    make.configure(command=lambda: make_schedule(frm, root, tk, ttk, saved))


def make_schedule(parent, root, tk, ttk, on_saved):
    """Create a schedule (schedgen.py): the choices, the season it makes (team by team, year by year), and Save, which
    adds it to the Schedule tab's list as one of yours."""
    import random
    import schedgen as G
    import schedules as SCH

    win = tk.Toplevel(parent)
    win.title("Create a schedule")
    win.transient(parent.winfo_toplevel())
    win.resizable(False, False)
    f = ttk.Frame(win, padding=14)
    f.grid()
    o = G.default_options()
    state = {"seed": random.randrange(10**9), "texts": None, "opts": None, "job": None, "busy": 0}
    games = tk.StringVar(value=str(o["games"]))
    modes = {"real": "2005's matchups", "choose": "Choose the matchups", "rotate": "A new matchup each year",
             "off": "None"}
    hosts = {"alternate": "AL and NL take turns", "AL": "AL hosts", "NL": "NL hosts"}
    mode = tk.StringVar(value=modes["real"])
    host = tk.StringVar(value=hosts["alternate"])
    rivals = tk.BooleanVar(value=True)

    ttk.Label(f, text="Create a schedule", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=4,
                                                                             sticky="w")
    ttk.Label(f, foreground="#666", wraplength=520, justify="left", text=(
        "Every team plays the same number of games (an even number), exactly half of them at home, in 2 to 4-game "
        "series, with a different season for each of the three dynasty years. Regenerate makes another one with the "
        "same choices.")).grid(
        row=1, column=0, columnspan=4, sticky="w", pady=(0, 10))
    opts = ttk.Frame(f)
    opts.grid(row=2, column=0, columnspan=4, sticky="w")
    ttk.Label(opts, text="Games a team").grid(row=0, column=0, sticky="w")
    ttk.Spinbox(opts, from_=G.MIN_GAMES, to=G.MAX_GAMES, increment=2, textvariable=games, width=6).grid(
        row=0, column=1, sticky="w", padx=(6, 18))
    ttk.Label(opts, text="All-Star Game").grid(row=0, column=2, sticky="w")
    ttk.Combobox(opts, state="readonly", width=20, textvariable=host, values=list(hosts.values())).grid(
        row=0, column=3, sticky="w", padx=(6, 0))
    ttk.Label(opts, text="Interleague").grid(row=1, column=0, sticky="w", pady=(6, 0))
    ttk.Combobox(opts, state="readonly", width=24, textvariable=mode, values=list(modes.values())).grid(
        row=1, column=1, columnspan=2, sticky="w", padx=(6, 0), pady=(6, 0))
    ttk.Checkbutton(opts, text="Natural rivals every year", variable=rivals).grid(
        row=1, column=3, sticky="w", padx=(6, 0), pady=(6, 0))
    pair_row = ttk.Frame(opts)
    pv = {}
    for i, al in enumerate(G.AL):
        ttk.Label(pair_row, text=al + " vs").pack(side="left", padx=(0 if i == 0 else 10, 4))
        pv[al] = tk.StringVar(value=G.REAL_PAIRING[al])
        ttk.Combobox(pair_row, state="readonly", width=10, textvariable=pv[al], values=list(G.NL)).pack(side="left")

    # the season it makes
    view = ttk.Frame(f)
    view.grid(row=3, column=0, columnspan=4, sticky="we", pady=(12, 0))
    top = ttk.Frame(view)
    top.grid(row=0, column=0, sticky="w")
    team = tk.StringVar(value=G.NAMES["NYY"])
    year = tk.StringVar(value="Year 1")
    abbr = {v: k for k, v in G.NAMES.items()}
    ttk.Label(top, text="Team").pack(side="left")
    ttk.Combobox(top, state="readonly", width=22, values=sorted(G.NAMES.values()), textvariable=team).pack(
        side="left", padx=(6, 14))
    ttk.Label(top, text="Dynasty year").pack(side="left")
    ttk.Combobox(top, state="readonly", width=8, values=["Year 1", "Year 2", "Year 3"], textvariable=year).pack(
        side="left", padx=(6, 14))
    regen = ttk.Button(top, text="Regenerate")
    regen.pack(side="left")
    summary = ttk.Label(view, wraplength=520, justify="left")
    summary.grid(row=1, column=0, sticky="w", pady=(8, 6))
    tree = ttk.Treeview(view, columns=("date", "game", "half"), show="headings", height=11)
    for c, t, w in (("date", "Date", 120), ("game", "Game", 230), ("half", "Half", 150)):
        tree.heading(c, text=t)
        tree.column(c, width=w, anchor="w")
    tree.grid(row=2, column=0, sticky="we")
    sb = ttk.Scrollbar(view, orient="vertical", command=tree.yview)
    sb.grid(row=2, column=1, sticky="ns")
    tree.configure(yscrollcommand=sb.set)

    # name and save
    bottom = ttk.Frame(f)
    bottom.grid(row=4, column=0, columnspan=4, sticky="we", pady=(12, 0))
    ttk.Label(bottom, text="Name").pack(side="left")
    name = tk.StringVar()
    ttk.Entry(bottom, textvariable=name, width=34).pack(side="left", padx=(6, 10))
    save = ttk.Button(bottom, text="Save", state="disabled")
    save.pack(side="left")
    ttk.Button(bottom, text="Close", command=win.destroy).pack(side="right")
    msg = ttk.Label(f, wraplength=520, justify="left")
    msg.grid(row=5, column=0, columnspan=4, sticky="w", pady=(8, 0))

    def choices():
        try:
            n = int(games.get())
        except ValueError:
            n = 0
        if not G.MIN_GAMES <= n <= G.MAX_GAMES or n % 2:
            raise ValueError(f"games a team: an even number from {G.MIN_GAMES} to {G.MAX_GAMES}, so every team "
                             "plays exactly half at home")
        m = next(k for k, v in modes.items() if v == mode.get())
        pairing = {al: pv[al].get() for al in G.AL}
        if m == "choose" and sorted(pairing.values()) != sorted(G.NL):
            raise ValueError("give each AL division a different NL division")
        if m != "off" and n < G.MIN_INTERLEAGUE:
            raise ValueError(f"with interleague games, a season needs at least {G.MIN_INTERLEAGUE} games a team "
                             "(so every team plays some): pick more games, or None for interleague")
        return {"games": n, "interleague": m, "pairing": pairing, "rivals": bool(rivals.get()),
                "all_star": next(k for k, v in hosts.items() if v == host.get())}

    def describe(op):
        il = {"real": "2005's interleague matchups", "choose": "interleague " + ", ".join(
            f"{a} vs {op['pairing'][a]}" for a in G.AL), "rotate": "a new interleague matchup each year",
            "off": "no interleague"}[op["interleague"]]
        riv = ", natural rivals every year" if op["rivals"] and op["interleague"] != "off" else ""
        star = {"AL": "the AL hosts", "NL": "the NL hosts", "alternate": "the AL and NL take turns"}[op["all_star"]]
        return f"Created by you: {op['games']} games a team, {il}{riv}; at the All-Star Game {star}."

    def default_name(op):
        il = {"real": "", "choose": ", chosen interleague", "rotate": ", rotating interleague",
              "off": ", no interleague"}[op["interleague"]]
        return f"{op['games']} games{il}"

    def show(*_):
        texts, op = state["texts"], state["opts"]
        tree.delete(*tree.get_children())
        if not texts:
            return
        y = int(year.get().split()[-1])
        tm = abbr[team.get()]
        rows, c = G.team_view(texts[y - 1], tm)
        div = G.DIV[tm]
        pairing = G.pairing_for(op, y)
        il = ""
        if pairing:
            other = pairing.get(div) or next((a for a, n in pairing.items() if n == div), "")
            il = f" (the {other})"
        summary.configure(text=(
            f"{len(rows)} games: {c['home']} at home, {c['away']} away. {c['division']} against the {div}, "
            f"{c['league']} against the rest of the league, {c['interleague']} interleague{il}. "
            f"The All-Star Game: {G.host_for(op, y)} hosts."))
        star = [ln.split(",") for ln in texts[y - 1].decode("latin-1").splitlines() if ",-," in ln]
        if star:
            m, dd, yy = map(int, star[0][0].split("/"))
            rows = sorted(rows + [(datetime.date(yy, m, dd), "AL", True, "-")], key=lambda x: x[0])
        for d, opp, hm, half in rows:
            when = d.strftime("%a %b ") + str(d.day)
            if half == "-":
                tree.insert("", "end", values=(when, "All-Star Game", "break"))
            else:
                tree.insert("", "end", values=(when, ("vs " if hm else "at ") + G.NAMES.get(opp, opp),
                                               "first half" if half == "0" else "second half"))

    def make(*_):
        """The season for the choices now (in the background: a long one takes a moment)."""
        state["job"] = None
        try:
            op = choices()
        except ValueError as e:
            state["texts"] = None
            save.configure(state="disabled")
            summary.configure(text="")
            tree.delete(*tree.get_children())
            msg.configure(text=str(e), foreground="#a33")
            return
        state["busy"] += 1
        ticket = state["busy"]
        seed = state["seed"]
        msg.configure(text="Making the season\u2026", foreground="#555")
        save.configure(state="disabled")

        def work():
            try:
                texts, err = SCH.generate(op, seed), None
            except SCH.ScheduleError as e:
                texts, err = None, str(e)
            try:
                win.after(0, lambda: done(ticket, op, texts, err))
            except (tk.TclError, RuntimeError):
                pass  # the window was closed meanwhile
        threading.Thread(target=work, daemon=True).start()

    def done(ticket, op, texts, err):
        if ticket != state["busy"] or not win.winfo_exists():
            return  # the choices changed meanwhile: a newer one is on its way
        if err:
            state["texts"] = None
            msg.configure(text=f"Couldn't make that season: {err}", foreground="#a33")
            return
        old = state["opts"]
        state["texts"], state["opts"] = texts, op
        if not name.get().strip() or (old and name.get().strip() == default_name(old)):
            name.set(default_name(op))
        save.configure(state="normal")
        msg.configure(text="")
        show()

    def changed(*_):
        if mode.get() == modes["choose"]:
            pair_row.grid(row=2, column=0, columnspan=4, sticky="w", pady=(6, 0))
        else:
            pair_row.grid_remove()
        if state["job"]:
            win.after_cancel(state["job"])
        state["job"] = win.after(400, make)

    def regenerate():
        state["seed"] = random.randrange(10**9)
        make()

    def do_save():
        if not state["texts"]:
            return
        try:
            e = SCH.save_made(root, state["texts"], name.get(), state["opts"], state["seed"],
                              describe(state["opts"]))
        except (SCH.ScheduleError, OSError) as e:
            msg.configure(text=f"Not saved: {e}", foreground="#a33")
            return
        win.destroy()
        on_saved(e)

    for v in (games, mode, host, rivals, *pv.values()):
        v.trace_add("write", changed)
    team.trace_add("write", show)
    year.trace_add("write", show)
    regen.configure(command=regenerate)
    save.configure(command=do_save)
    make()
    centre(win)


def _checkbox_images(tk):
    """A ticked and an empty checkbox (13 x 13), drawn, for the rows of a list."""
    imgs = []
    for ticked in (False, True):
        im = tk.PhotoImage(width=13, height=13)
        im.put("#ffffff", to=(0, 0, 13, 13))
        im.put("#333333", to=(0, 0, 13, 1)); im.put("#333333", to=(0, 12, 13, 13))
        im.put("#333333", to=(0, 0, 1, 13)); im.put("#333333", to=(12, 0, 13, 13))
        if ticked:  # a check mark
            for x, y in ((3, 6), (4, 7), (5, 8), (6, 7), (7, 6), (8, 5), (9, 4)):
                im.put("#111111", to=(x, y, x + 1, y + 2))
        imgs.append(im)
    return imgs


def mods_tab(tabs, root, tk, ttk):
    """Mods: a list of the mods (a checkbox, name, file types and size each), Add a mod and Open mods folder; a right
    click on a mod renames, opens, exports or removes it (mods.py)."""
    import mods as MD
    from tkinter import filedialog

    # laid out as the Saves tab is: a bold heading, a line about the list, the list, a bar of buttons, a note
    frm = ttk.Frame(tabs, padding=12)
    tabs.add(frm, text="Mods")
    frm.columnconfigure(0, weight=1)
    ttk.Label(frm, text="Mods", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 6))
    ttk.Label(frm, wraplength=520, justify="left", text=(
        "Tick a mod to use it: its files take the place of the game's files of the same name, the next time the "
        "game starts. Your game files stay as they are.")).grid(row=1, column=0, sticky="w", pady=(0, 8))

    box = ttk.Frame(frm)
    box.grid(row=2, column=0, sticky="we")
    box.columnconfigure(0, weight=1)
    tree = ttk.Treeview(box, columns=("types", "size"), show="tree headings", selectmode="browse", height=10)
    tree.heading("#0", text="Mod")
    tree.heading("types", text="File type")
    tree.heading("size", text="Size")
    tree.column("#0", width=330, anchor="w")
    tree.column("types", width=160, anchor="w")
    tree.column("size", width=80, anchor="e")
    sb = ttk.Scrollbar(box, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.grid(row=0, column=0, sticky="we")
    boxes = _checkbox_images(tk)
    tree._boxes = boxes  # kept, or Tk drops the images

    bar = ttk.Frame(frm)
    bar.grid(row=3, column=0, sticky="we", pady=(8, 0))
    add_btn = ttk.Button(bar, text="Add a mod\u2026", command=lambda: add_menu())
    add_btn.pack(side="left")
    import windups06
    windups06.installed(root)  # (a mod from before its name changed gets the new one)
    six_btn = ttk.Button(bar, text="MVP 06 content\u2026", command=lambda: deliveries06())
    six_btn.pack(side="left", padx=(6, 0))
    ttk.Button(bar, text="Open mods folder", command=lambda: open_folder(MD.mods_dir(root))).pack(side="right")
    hint = ttk.Label(bar, text="", foreground="#888")
    hint.pack(side="left", padx=10)
    note = ttk.Label(frm, text="", foreground="#666", wraplength=560, justify="left")
    note.grid(row=4, column=0, sticky="w", pady=(6, 0))
    items = []

    # the game's memory (memory_mb), for mods that load more than the Xbox could hold
    import settings as ST
    more_ram = tk.BooleanVar(value=ST.read(root).get("memory_mb", 64) == 128)

    def ram_changed():
        ST.write(root, {"memory_mb": 128 if more_ram.get() else 64})
        say("Memory doubled. Restart the game if it's running." if more_ram.get() else
            "Memory back to the Xbox's. Restart the game if it's running.")
    # (one line, and the list two rows shorter for it: the Launcher stays the height it was)
    ttk.Checkbutton(frm, text="Double the game's memory (128 MB): for mods bigger than the Xbox could fit (experimental)",
                    variable=more_ram, command=ram_changed).grid(row=5, column=0, sticky="w", pady=(4, 0))
    frm.bind("<Map>", lambda _: more_ram.set(ST.read(root).get("memory_mb", 64) == 128), add="+")

    def say(text, colour="#1a7f37"):
        note.configure(text=text, foreground=colour)

    def refresh(select=None):
        keep = select or (items[selected()][0] if selected() is not None else None)
        items[:] = MD.read_list(root)
        tree.delete(*tree.get_children())
        for i, (name, on) in enumerate(items):
            types, size = MD.summary(root, name)
            iid = tree.insert("", "end", text="  " + name, image=boxes[on], values=(types, MD.size_text(size)))
            if name == keep:
                tree.selection_set(iid)
                tree.see(iid)
        if len(items) > 10:  # a scrollbar only when the list is longer than it shows
            sb.grid(row=0, column=1, sticky="ns")
        else:
            sb.grid_remove()
        if not items:
            say("No mods yet: add one, or put a mod's folder in the mods folder.", "#666")
        elif note.cget("text").startswith("No mods yet"):
            say("")
        lost = [f"{name}: {c} of its files come from {o} instead (added first)"
                for name, cl in MD.clashes(root, items).items() for o, c, wins in cl if not wins]
        if lost:
            say("\n".join(lost), "#8a5a00")

    def selected():
        sel = tree.selection()
        return tree.index(sel[0]) if sel else None

    def set_on(i, on):
        items[i] = (items[i][0], on)
        try:
            MD.write_list(root, items)
        except OSError as e:
            say(f"Couldn't save the mod list: {e}", "#a33")
            return
        say("")
        refresh(items[i][0])
        if not note.cget("text"):
            say(f"{items[i][0]} {'on' if on else 'off'}. Restart the game if it's running.")

    def click(event):
        row = tree.identify_row(event.y)
        if row and tree.identify_column(event.x) == "#0" and (
                "image" in str(tree.identify_element(event.x, event.y)).lower() or event.x < 40):
            i = tree.index(row)
            set_on(i, not items[i][1])
            return "break"

    def space(_):
        i = selected()
        if i is not None:
            set_on(i, not items[i][1])
        return "break"

    tree.bind("<Button-1>", click)
    tree.bind("<space>", space)
    def double(event):  # on a name (not its checkbox): rename
        row = tree.identify_row(event.y)
        if row and event.x >= 40:
            rename(tree.index(row))

    tree.bind("<Double-1>", double)

    def open_folder(path):
        os.makedirs(path, exist_ok=True)
        if os.name == "nt":
            os.startfile(path)

    def context(event):
        row = tree.identify_row(event.y)
        if not row:
            return
        tree.selection_set(row)
        i = tree.index(row)
        name, on = items[i]
        m = tk.Menu(frm, tearoff=0)
        m.add_command(label="Turn off" if on else "Turn on", command=lambda: set_on(i, not on))
        m.add_separator()
        m.add_command(label="Rename\u2026", command=lambda: rename(i))
        m.add_command(label="Open folder", command=lambda: open_folder(os.path.join(MD.mods_dir(root), name)))
        m.add_command(label="Export as zip\u2026", command=lambda: export(i))
        m.add_separator()
        m.add_command(label="Remove\u2026", command=lambda: remove(i))
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            m.grab_release()

    tree.bind("<Button-3>", context)

    def deliveries06():
        """The mod "MVP 06 Content" made from the player's MVP 2006 (windups06.py): its MVP06-Plus found, or its disc
        chosen."""
        import updater
        import windups06 as W
        from tkinter import messagebox
        if not MD.Assets(root):
            say("Install the game first (the Install tab).", "#a33")
            return
        if updater.game_running():
            say("Close MVP05.exe first.", "#a33")
            return
        src = W.find06(root, launcher_option(root, "mvp06_folder", ""))
        if not messagebox.askokcancel("MVP 06 content", (
                "MVP 06's 27 pitching deliveries and 36 batting stances in MVP 05. Pick them in the Save Editor. Made from "
                "your own MVP 06 NCAA Baseball for Xbox.\n\n" +
                (f"Found: {src}" if src else "Next: pick your MVP 06 Xbox disc (.iso).") +
                "\n\nWith the mod off, those players use the closest MVP 05 ones."), parent=frm):
            return
        if not src:
            src = filedialog.askopenfilename(title="Your MVP 06 NCAA Baseball Xbox disc", parent=frm, filetypes=[
                ("Xbox disc, or default.xbe", "*.iso *.xiso *.xbe"), ("All files", "*.*")])
            if not src:
                return
            src = os.path.dirname(src) if src.lower().endswith(".xbe") else os.path.normpath(src)
        six_btn.configure(state="disabled")

        def finish(text, colour):
            six_btn.configure(state="normal")
            refresh(W.NAME)
            say(text, colour)

        def work():
            try:
                W.make(root, src, lambda text: frm.after(0, lambda: say(text, "#666")))
                done = "MVP 06 content on. Its deliveries and stances are in the Save Editor's lists, after MVP 05's.", "#1a7f37"
            except (W.WindupError, discs.DiscError, OSError) as e:
                done = f"Stopped: {e}", "#a33"
            except Exception:
                done = "Something went wrong:\n" + traceback.format_exc(limit=-3), "#a33"
            frm.after(0, lambda: finish(*done))

        threading.Thread(target=work, daemon=True).start()

    def add_menu():
        m = tk.Menu(frm, tearoff=0)
        m.add_command(label="From a folder\u2026", command=lambda: add(pick_folder))
        m.add_command(label="From files or a zip\u2026", command=lambda: dropped(pick_files() or []))
        m.tk_popup(add_btn.winfo_rootx(), add_btn.winfo_rooty() + add_btn.winfo_height())

    def ask_name(title, start, current=None):
        """The name typed in a small window (start in it, all selected); None if cancelled."""
        w = frm.winfo_toplevel()
        win = tk.Toplevel(w)
        win.title(title)
        win.transient(w)
        win.resizable(False, False)
        f = ttk.Frame(win, padding=14)
        f.grid()
        ttk.Label(f, text="Name").grid(row=0, column=0, sticky="w")
        var = tk.StringVar(value=start)
        entry = ttk.Entry(f, textvariable=var, width=44)
        entry.grid(row=1, column=0, columnspan=2, sticky="we", pady=(2, 0))
        err = ttk.Label(f, text="", foreground="#a33", wraplength=320, justify="left")
        err.grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))
        result = []

        def ok(_=None):
            problem = MD.name_problem(root, var.get(), current)
            if problem:
                err.configure(text=problem)
                return
            result.append(var.get().strip())
            win.destroy()

        bar_ = ttk.Frame(f)
        bar_.grid(row=3, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(bar_, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(bar_, text="OK", command=ok).pack(side="right", padx=6)
        entry.bind("<Return>", ok)
        win.bind("<Escape>", lambda e: win.destroy())
        centre(win)
        entry.focus_set()
        entry.select_range(0, "end")
        win.grab_set()
        win.wait_window()
        return result[0] if result else None

    def rename(i):
        old = items[i][0]
        new = ask_name("Rename the mod", old, current=old)
        if new is None or new == old:
            return
        problem = MD.rename(root, old, new)
        if problem:
            say(problem, "#a33")
            return
        refresh(new)
        say(f"Renamed {old} to {new}.")

    def export(i):
        name = items[i][0]
        dest = filedialog.asksaveasfilename(title="Export " + name, parent=frm, initialfile=name + ".zip",
                                            defaultextension=".zip", filetypes=[("Zip", "*.zip")])
        if not dest:
            return
        try:
            n = MD.export_zip(root, name, dest)
        except OSError as e:
            say(f"Couldn't export {name}: {e}", "#a33")
            return
        say(f"Exported {name} ({n} file{'s' if n != 1 else ''}) to {dest}.")

    def remove(i):
        name = items[i][0]
        from tkinter import messagebox
        if messagebox.askyesno("Remove the mod?", f"Remove {name}? Your game files aren't touched.", parent=frm):
            try:
                MD.remove(root, name)
            except OSError as e:
                say(f"Couldn't remove {name}: {e.strerror or e}. Close the game and any program using it, then try "
                    "again.", "#a33")
                return
            refresh()
            say(f"Removed {name}.")

    def pick_places(planned):
        """{path in the mod: [game paths]} for the files the game has in several places; None if cancelled."""
        picks = [(p, t) for p, st, t in planned if st == "pick"]
        if not picks:
            return {}
        w = frm.winfo_toplevel()
        win = tk.Toplevel(w)
        win.title("Where do these files go?")
        win.transient(w)
        win.grab_set()
        f = ttk.Frame(win, padding=14)
        f.grid()
        ttk.Label(f, wraplength=560, justify="left", text=(
            "The game has each of these files in more than one place. Pick where the mod's file goes.")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        rows, result = [], {}
        for i, (path, targets) in enumerate(picks[:40]):
            ttk.Label(f, text=path, wraplength=250, justify="left").grid(row=1 + i, column=0, sticky="w", pady=2)
            choices = [f"All {len(targets)} places"] + targets + ["Leave it out"]
            var = tk.StringVar(value=choices[0])
            ttk.Combobox(f, textvariable=var, values=choices, state="readonly", width=44).grid(
                row=1 + i, column=1, sticky="w", padx=(10, 0), pady=2)
            rows.append((path, targets, var))
        if len(picks) > 40:
            ttk.Label(f, foreground="#666", text=f"The other {len(picks) - 40} go in every place.").grid(
                row=42, column=0, columnspan=2, sticky="w")

        def ok():
            for path, targets in picks:
                result[path] = targets
            for path, targets, var in rows:
                v = var.get()
                result[path] = targets if v.startswith("All ") else [] if v == "Leave it out" else [v]
            win.destroy()

        bar = ttk.Frame(f)
        bar.grid(row=43, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(bar, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(bar, text="Add the mod", command=ok).pack(side="right", padx=6)
        centre(win)
        win.wait_window()
        return result if result else None

    def add(pick):
        assets = MD.Assets(root)
        if not assets:
            say("Install the game first (the Install tab): a mod's files are matched to the game's.", "#a33")
            return
        chosen = pick()
        if not chosen:
            return
        try:
            src = (MD.from_folder(chosen[0]) if os.path.isdir(chosen[0]) else
                   MD.from_zip(chosen[0]) if len(chosen) == 1 and chosen[0].lower().endswith(".zip") else
                   MD.from_files(list(chosen)))
        except Exception as e:  # a damaged zip, say
            say(f"Couldn't read that: {e}", "#a33")
            return
        try:
            planned = MD.plan(assets, src)
            if not any(st != "unknown" for _, st, _ in planned):
                say("None of those are game files, so there's nothing to add.", "#a33")
                return
            info = MD.source_info(src)
            start = info.get("title") or MD.suggested_name(list(chosen))
            name = ask_name("Name the mod", MD.unique_name(root, start) if MD.name_problem(root, start) else start)
            if name is None:
                return
            picks = pick_places(planned)
            if picks is None:
                say("Nothing added.", "#555")
                return
            say("Adding...", "#555")
            frm.update_idletasks()
            name, n = MD.install(root, src, planned, picks, name, info)
        except Exception as e:  # (no room, or a zip that's damaged, has a password or is packed another way)
            say(f"Couldn't add the mod: {e}", "#a33")
            return
        finally:
            src.close()
        left = [p for p, st, _ in planned if st == "unknown"]
        new = [t[0] for _, st, t in planned if st == "new"]
        say("")
        refresh(name)
        if not name:
            say("Nothing added.", "#555")
            return
        files = f"{n} file{'s' if n != 1 else ''}"
        if left or new:
            say(f"Added {name} ({files}), on, with {len(left) + len(new)} to look at. Restart the game if it's "
                "running.", "#8a5a00")
            import_report(name, files, left, new)
        elif not note.cget("text"):
            say(f"Added {name} ({files}), on. Restart the game if it's running.")

    def import_report(name, files, left, new):
        """After an import that wasn't all straight matches: every file left out, and every new one."""
        w = frm.winfo_toplevel()
        win = tk.Toplevel(w)
        win.title("Imported " + name)
        win.transient(w)
        f = ttk.Frame(win, padding=14)
        f.grid(sticky="nsew")
        win.columnconfigure(0, weight=1)
        win.rowconfigure(0, weight=1)
        f.columnconfigure(0, weight=1)
        f.rowconfigure(1, weight=1)
        parts = []
        if left:
            parts.append(f"{len(left)} left out")
        if new:
            parts.append(f"{len(new)} new")
        ttk.Label(f, text=f"{name}: {files} imported, {' and '.join(parts)}.",
                  font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        text = tk.Text(f, width=78, height=min(18, 4 + len(left) + len(new) + (3 if left and new else 0)),
                       wrap="word", relief="solid", borderwidth=1, padx=8, pady=6, font=("Segoe UI", 9))
        sb = ttk.Scrollbar(f, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=sb.set)
        text.grid(row=1, column=0, sticky="nsew")
        sb.grid(row=1, column=1, sticky="ns")
        text.tag_configure("head", font=("Segoe UI", 9, "bold"))
        text.tag_configure("why", foreground="#555")
        if left:
            text.insert("end", "Left out\n", "head")
            text.insert("end", "The game has no file with these names, so they weren't imported. A readme or a "
                               "picture is fine to leave out. If one should be a game file, its name may be "
                               "misspelled.\n", "why")
            for p in left:
                text.insert("end", "    " + p + "\n")
        if new:
            text.insert("end", ("\n" if left else "") + "New files\n", "head")
            text.insert("end", "These are in the game's folders, but the game has no file of that name there. "
                               "They were imported, but the game only uses one if another file asks for it. If "
                               "one should replace a game file, its name or folder may be wrong.\n", "why")
            for p in new:
                text.insert("end", "    " + p + "\n")
        text.configure(state="disabled")
        ttk.Button(f, text="OK", command=win.destroy).grid(row=2, column=0, columnspan=2, sticky="e", pady=(10, 0))
        win.bind("<Return>", lambda e: win.destroy())
        win.bind("<Escape>", lambda e: win.destroy())
        centre(win)
        win.grab_set()

    def pick_folder():
        p = filedialog.askdirectory(title="The mod's folder", parent=frm)
        return [p] if p else None

    def pick_files():
        ps = filedialog.askopenfilenames(title="The mod's files (or its zip)", parent=frm)
        return list(ps) if ps else None

    def dropped(paths):
        """Dragged onto the tab: each folder and each zip a mod of its own, loose files one mod together."""
        whole = [p for p in paths if os.path.isdir(p) or p.lower().endswith(".zip")]
        loose = [p for p in paths if p not in whole and os.path.isfile(p)]
        packed = [p for p in loose if p.lower().endswith((".rar", ".7z"))]
        loose = [p for p in loose if p not in packed]
        for group in [[p] for p in whole] + ([loose] if loose else []):
            add(lambda group=group: group)
        if packed:
            say(f"Unpack {os.path.basename(packed[0])} first, then add its folder: only a .zip can be added as it is.",
                "#a33")

    import dragdrop
    if dragdrop.accept(frm, dropped):
        hint.configure(text="Or drag a mod's folder, its zip or its files onto this tab.")
    refresh()


def music_tab(tabs, root, tk, ttk):
    """Music: custom songs in the game's EA SPORTS TRAX (music05.py; src/common/music.cpp plays them). One
    list: the custom songs (a checkbox, title, artist, album and length each), then each other game's songs
    imported from its disc (discmusic.py: MVP 2003-2005, MVP 06-07 NCAA, MLB The Show), a section a game, then MVP
    05's own nine (a checkbox each: in the mix or not). Import, Import from a game, Play and Remove;
    a right click on a song for the rest; a double click on a title, artist or album changes it."""
    import music05 as MU
    import queue
    from tkinter import filedialog

    frm = ttk.Frame(tabs, padding=12)
    tabs.add(frm, text="Music")
    frm.columnconfigure(0, weight=1)
    ttk.Label(frm, text="Music", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
    ttk.Label(frm, text="Your songs in the menus, each with a row on the Jukebox, and other games' soundtracks from your own discs. "
              "Untick any song to deactivate it.", foreground="#555", wraplength=600, justify="left").grid(
        row=1, column=0, sticky="w", pady=(2, 6))
    st = MU.read(root)
    st["on"] = True  # (the switch is gone: ticks alone say what plays)

    box = ttk.Frame(frm)
    box.grid(row=2, column=0, sticky="we")
    box.columnconfigure(0, weight=1)
    cols = ("artist", "album", "length")
    tree = ttk.Treeview(box, columns=cols, show="tree headings", selectmode="browse", height=14)
    tree.heading("#0", text="Song")
    tree.heading("artist", text="Artist")
    tree.heading("album", text="Album")
    tree.heading("length", text="Length")
    tree.column("#0", width=210, anchor="w")
    tree.column("artist", width=160, anchor="w")
    tree.column("album", width=172, anchor="w")
    tree.column("length", width=50, anchor="e")
    sb = ttk.Scrollbar(box, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.grid(row=0, column=0, sticky="we")
    sb.grid(row=0, column=1, sticky="ns")
    boxes = _checkbox_images(tk)
    part = tk.PhotoImage(width=13, height=13)  # (a section with some songs on: a dash)
    part.put("#ffffff", to=(0, 0, 13, 13))
    for edge in ((0, 0, 13, 1), (0, 12, 13, 13), (0, 0, 1, 13), (12, 0, 13, 13)):
        part.put("#333333", to=edge)
    part.put("#111111", to=(3, 6, 10, 8))
    tree._boxes = boxes + [part]
    tree.tag_configure("head", font=("Segoe UI", 9, "bold"))
    tree.tag_configure("off", foreground="#999")

    bar = ttk.Frame(frm)
    bar.grid(row=3, column=0, sticky="we", pady=(8, 0))
    ttk.Button(bar, text="Import…", command=lambda: pick()).pack(side="left")
    game_btn = ttk.Button(bar, text="Import from a game…", command=lambda: pick_game())
    game_btn.pack(side="left", padx=(6, 0))
    play_btn = ttk.Button(bar, text="Play", command=lambda: play())
    play_btn.pack(side="left", padx=(6, 0))
    ttk.Button(bar, text="Remove", command=lambda: remove()).pack(side="left", padx=(6, 0))
    ttk.Button(bar, text="Open music folder", command=lambda: open_folder()).pack(side="right")
    hint = ttk.Label(bar, text="", foreground="#888")
    hint.pack(side="left", padx=10)
    # while importing: a bar for the song converting, in the hint's place
    bar_var = tk.DoubleVar(value=0)
    progress = ttk.Progressbar(bar, orient="horizontal", mode="determinate", maximum=100, length=170,
                               variable=bar_var)
    note = ttk.Label(frm, text="", foreground="#666", wraplength=560, justify="left")
    note.grid(row=4, column=0, sticky="w", pady=(6, 0))
    rows = {}  # tree item -> ("mine", song id) or ("orig", k)
    heads = {}  # a section's row -> ("mine", None) custom songs, ("mine", game) a game's, or "orig": its checkbox
    # turns all its songs on or off
    counts = [0, 0]  # songs started in this batch, and in all
    names = MU.originals(root)
    jobs, results, played = queue.Queue(), queue.Queue(), queue.Queue()
    busy, playing = [], []

    def say(text, colour="#1a7f37"):
        note.configure(text=text, foreground=colour)

    def save():
        try:
            MU.write(root, st)
        except OSError as e:
            say(f"Couldn't save the music list: {e}", "#a33")
            return False
        return True

    def song(sid):
        return next((s for s in st["songs"] if s["id"] == sid), None)

    def refresh(select=None):
        keep = select or (rows.get(tree.selection()[0]) if tree.selection() else None)
        tree.delete(*tree.get_children())
        rows.clear()
        heads.clear()

        def look(ons):  # a section's checkbox: all on, none, or some
            return boxes[True] if ons and all(ons) else part if any(ons) else boxes[False]
        own = [s for s in st["songs"] if not s.get("game")]
        games = sorted({s["game"] for s in st["songs"] if s.get("game")})
        for game_ in [None] + games:
            ss = own if game_ is None else [s for s in st["songs"] if s.get("game") == game_]
            sec = tree.insert("", "end", text=" Custom songs" if game_ is None else f" {game_}", open=True,
                              tags=("head",), image=look([s.get("on", True) for s in ss]))
            heads[sec] = ("mine", game_)
            for s in ss:
                on = s.get("on", True)
                iid = tree.insert(sec, "end", text="  " + (s["title"] or s["source"]), image=boxes[on],
                                  values=(s["artist"], s["album"], MU.length_text(s["secs"])),
                                  tags=() if on else ("off",))
                rows[iid] = ("mine", s["id"])
            if game_ is None and not own:
                tree.insert(sec, "end", text="  Import songs, or drag them onto this tab", tags=("off",))
        game = tree.insert("", "end", text=" MVP 05 songs", open=True, tags=("head",), image=look(st["originals"]))
        heads[game] = "orig"
        for k, (title, artist, album, secs) in enumerate(names):
            on = st["originals"][k]
            iid = tree.insert(game, "end", text="  " + title, image=boxes[on],
                              values=(artist, album, MU.length_text(secs)),
                              tags=() if on else ("off",))
            rows[iid] = ("orig", k)
        for iid, r in rows.items():
            if r == keep:
                tree.selection_set(iid)
                tree.see(iid)
        if not any(s.get("on", True) for s in st["songs"]) and not any(st["originals"]):
            say("Nothing is ticked, so the game plays its own songs.", "#8a5a00")
        elif len(MU.plan(st)) > MU.MOST:
            say(f"The Jukebox holds {MU.MOST} songs: the last {len(MU.plan(st)) - MU.MOST} ticked won't play.", "#8a5a00")

    def toggle(r):
        if r[0] == "mine":
            s = song(r[1])
            s["on"] = not s.get("on", True)
        else:
            st["originals"][r[1]] = not st["originals"][r[1]]
        if save():
            say("")
            refresh(r)

    def section(which):
        """a section's songs: ("mine", None) the custom ones, ("mine", game) that game's"""
        return [s for s in st["songs"] if (s.get("game") or None) == which[1]]

    def toggle_all(which):
        """a section's checkbox: every song in it on, or (all on already) off"""
        if which != "orig":
            ss = section(which)
            if not ss:
                return
            on = not all(s.get("on", True) for s in ss)
            for s in ss:
                s["on"] = on
        else:
            on = not all(st["originals"])
            st["originals"] = [on] * MU.SLOTS
        if save():
            say("")
            refresh()

    def click(event):
        iid = tree.identify_row(event.y)
        if iid in heads:
            if "image" in str(tree.identify_element(event.x, event.y)).lower():
                toggle_all(heads[iid])
                return "break"
            return
        r = rows.get(iid)
        if not r:
            return
        col = tree.identify_column(event.x)
        if col == "#0" and ("image" in str(tree.identify_element(event.x, event.y)).lower() or 18 < event.x < 44):
            toggle(r)
            return "break"

    tree.bind("<Button-1>", click)
    def space(_):
        sel = tree.selection()[0] if tree.selection() else None
        if sel in rows:
            toggle(rows[sel])
        elif sel in heads:
            toggle_all(heads[sel])
        return "break"
    tree.bind("<space>", space)

    def edit(iid, field):
        """a custom song's title, artist or album typed over in place"""
        r = rows.get(iid)
        s = song(r[1])
        col = {"title": "#0", "artist": "#1", "album": "#2"}[field]
        tree.see(iid)
        x, y, w, h = tree.bbox(iid, col)
        if col == "#0":
            x, w = x + 40, w - 40
        var = tk.StringVar(value=s[field])
        ed = ttk.Entry(tree, textvariable=var)
        ed.place(x=x, y=y, width=max(w, 80), height=h)
        ed.focus_set()
        ed.select_range(0, "end")
        done = []

        def finish(_=None):
            if done:
                return
            done.append(1)
            v = var.get().strip()
            ed.destroy()
            s[field] = v[:MU.ROOM]
            if save():
                refresh(r)
                if len(v) > MU.ROOM:
                    say(f"Names are kept to {MU.ROOM} characters.", "#8a5a00")

        ed.bind("<Return>", finish)
        ed.bind("<FocusOut>", finish)
        ed.bind("<Escape>", lambda e: (done.append(1), ed.destroy()))

    def double(event):
        iid = tree.identify_row(event.y)
        r = rows.get(iid)
        field = {"#0": "title", "#1": "artist", "#2": "album"}.get(tree.identify_column(event.x))
        if r and r[0] == "mine" and field and event.x >= 44:
            edit(iid, field)
            return "break"

    tree.bind("<Double-1>", double)

    def context(event):
        iid = tree.identify_row(event.y)
        r = rows.get(iid)
        if iid in heads and heads[iid] != "orig" and heads[iid][1]:
            game_ = heads[iid][1]
            m = tk.Menu(frm, tearoff=0)
            m.add_command(label=f"Remove {game_}'s songs", command=lambda: remove_game(game_))
            try:
                m.tk_popup(event.x_root, event.y_root)
            finally:
                m.grab_release()
            return
        if not r:
            return
        tree.selection_set(iid)
        m = tk.Menu(frm, tearoff=0)
        m.add_command(label="Stop" if playing else "Play", command=play)
        if r[0] == "mine":
            s = song(r[1])
            m.add_command(label="Turn off" if s.get("on", True) else "Turn on", command=lambda: toggle(r))
            m.add_separator()
            for f, label in (("title", "Change title"), ("artist", "Change artist"), ("album", "Change album")):
                m.add_command(label=label + "…", command=lambda f=f: edit(iid, f))
            m.add_separator()
            m.add_command(label="Remove", command=remove)
        else:
            on = st["originals"][r[1]]
            m.add_command(label="Turn off" if on else "Turn on", command=lambda: toggle(r))
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            m.grab_release()

    tree.bind("<Button-3>", context)

    # importing: one song at a time, off Tk's thread
    def add_paths(paths):
        for p in paths:
            if isinstance(p, tuple) or os.path.isfile(p):
                jobs.put(p)
                counts[1] += 1
        if not busy and not jobs.empty():
            busy.append(1)
            hint.pack_forget()
            progress.pack(side="left", padx=10)
            threading.Thread(target=work, daemon=True).start()
            poll()

    def work():
        while True:
            try:
                p = jobs.get_nowait()
            except queue.Empty:
                break
            name = p[2]["title"] if isinstance(p, tuple) else os.path.basename(p)
            results.put(("next", None))
            try:
                if isinstance(p, tuple):  # (a song from another game's disc: ("disc", its path, its track))
                    s = MU.add_track(root, p[1], p[2],
                                     lambda text, name=name: results.put(("say", (name, text))),
                                     lambda f: results.put(("frac", f)))
                else:
                    s = MU.add(root, dict(st, songs=[]), p,
                               lambda text, name=name: results.put(("say", (name, text))),
                               lambda f: results.put(("frac", f)))
                results.put(("song", s))
            except Exception as e:  # (one bad file doesn't stop the rest)
                results.put(("fail", f"{name}: couldn't read it ({e})"))
        results.put(("done", None))

    def poll():
        try:
            while True:
                kind, val = results.get_nowait()
                if kind == "next":
                    counts[0] += 1
                    bar_var.set(0)
                elif kind == "frac":
                    bar_var.set(val * 100)
                elif kind == "say":
                    many = f" ({counts[0]} of {counts[1]})" if counts[1] > 1 else ""
                    say(f"Importing {val[0]}{many}: {val[1].lower()}…", "#666")
                elif kind == "song":
                    st["songs"].append(val)
                    save()
                    refresh(("mine", val["id"]))
                    say(f"Imported {val['title'] or val['source']}.")
                elif kind == "fail":
                    say(val, "#a33")
                elif kind == "done":
                    busy.clear()
                    if jobs.empty():
                        progress.pack_forget()
                        hint.pack(side="left", padx=10)
                        counts[:] = [0, 0]
                    add_paths([])
                    return
        except queue.Empty:
            pass
        frm.after(150, poll)

    def pick():
        ps = filedialog.askopenfilenames(title="Import songs", parent=frm, filetypes=[
            ("Music", "*.mp3 *.wma *.m4a *.aac *.flac *.ogg *.wav"), ("All files", "*.*")])
        if ps:
            add_paths(list(ps))

    def remove_game(game_):
        ss = [s for s in st["songs"] if s.get("game") == game_]
        for s in ss:
            MU.remove(root, st, s["id"])
        if save():
            refresh()
            say(f"Removed {game_}'s {len(ss)} song{'s' if len(ss) != 1 else ''}.")

    def pick_game():
        """another game's soundtrack: a disc image or a game folder, then which of its songs"""
        m = tk.Menu(frm, tearoff=0)
        m.add_command(label="A disc image (.iso, .gcm)…", command=lambda: open_game(filedialog.askopenfilename(
            title="A game's disc image", parent=frm,
            filetypes=[("Disc images", "*.iso *.gcm *.xiso *.img"), ("All files", "*.*")])))
        m.add_command(label="A game folder (an extracted Xbox or PS3 game)…", command=lambda: open_game(
            filedialog.askdirectory(title="A game's folder", parent=frm, mustexist=True)))
        try:
            m.tk_popup(game_btn.winfo_rootx(), game_btn.winfo_rooty() + game_btn.winfo_height())
        finally:
            m.grab_release()

    def open_game(path):
        if not path:
            return
        say("Reading the disc…", "#666")
        found = queue.Queue()

        def go():
            try:
                import discmusic
                found.put(discmusic.soundtrack(path))
            except Exception as e:
                found.put(e)
        threading.Thread(target=go, daemon=True).start()

        def wait():
            try:
                got = found.get_nowait()
            except queue.Empty:
                frm.after(100, wait)
                return
            if isinstance(got, Exception):
                say(f"Couldn't read that: {got}", "#a33")
                return
            say("")
            choose_tracks(got)
        frm.after(100, wait)

    def choose_tracks(sound):
        """the game's songs, ticked to import (the ones already imported greyed out)"""
        have = {s.get("disc") for s in st["songs"]}
        win = tk.Toplevel(frm)
        win.title(f"Songs from {sound['game']} ({sound['console']})")
        win.transient(frm.winfo_toplevel())
        f = ttk.Frame(win, padding=12)
        f.pack(fill="both", expand=True)
        f.columnconfigure(0, weight=1)
        f.rowconfigure(1, weight=1)
        many = len(sound["tracks"]) > 20
        named = sum(1 for t in sound["tracks"] if t.get("artist"))
        ttk.Label(f, wraplength=520, justify="left", foreground="#555", text=(
            (f"{named} songs on this disc, then {len(sound['tracks']) - named} other tracks (the game's short music "
             "cues and sounds, unticked)." if named and len(sound["tracks"]) - named > 20 else
             f"{len(sound['tracks'])} songs on this disc.") +
            " Tick the ones to import: they're converted for MVP 05 "
            "and go in their own section of the list, each with a row on the Jukebox." + (
                " Tracks with no names can be played here first, and named after importing (double click the title)."
                if any(t["title"].startswith("Track ") for t in sound["tracks"]) else "") + (
                " The short ones (under 90 seconds) start unticked." if many and not named else "") + (
                " These are MVP 05's own songs, which the game already has." if sound["game"] == "MVP Baseball 2005"
                else ""))).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        t2 = ttk.Treeview(f, columns=("artist", "length"), show="tree headings", selectmode="browse", height=14)
        t2.heading("#0", text="Song")
        t2.heading("artist", text="Artist")
        t2.heading("length", text="Length")
        t2.column("#0", width=260)
        t2.column("artist", width=170)
        t2.column("length", width=60, anchor="e")
        sb2 = ttk.Scrollbar(f, orient="vertical", command=t2.yview)
        t2.configure(yscrollcommand=sb2.set)
        t2.grid(row=1, column=0, sticky="nsew")
        sb2.grid(row=1, column=1, sticky="ns")
        t2.tag_configure("off", foreground="#999")
        ticks, items = {}, {}
        for tr in sound["tracks"]:
            done_ = tr["key"] in have
            on = not done_ and (tr["secs"] >= 90 or not many)
            iid = t2.insert("", "end", text="  " + tr["title"] + ("   (imported)" if done_ else ""),
                            image=boxes[on], values=(tr["artist"], MU.length_text(tr["secs"])),
                            tags=("off",) if done_ else ())
            ticks[iid], items[iid] = on, tr
        bar2 = ttk.Frame(f)
        bar2.grid(row=2, column=0, columnspan=2, sticky="we", pady=(8, 0))
        go_btn = ttk.Button(bar2, text="Import")
        go_btn.pack(side="right")
        ttk.Button(bar2, text="Cancel", command=lambda: (stop2(), win.destroy())).pack(side="right", padx=6)
        ttk.Button(bar2, text="Tick all", command=lambda: set_all(True)).pack(side="left")
        ttk.Button(bar2, text="Untick all", command=lambda: set_all(False)).pack(side="left", padx=6)
        play2 = ttk.Button(bar2, text="Play")
        play2.pack(side="left", padx=(6, 0))
        note2 = ttk.Label(f, text="", foreground="#666")
        note2.grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))
        heard = []

        def label():
            n = sum(1 for i, v in ticks.items() if v)
            go_btn.configure(text=f"Import {n} song{'s' if n != 1 else ''}", state="normal" if n else "disabled")

        def mark(iid, on):
            if items[iid]["key"] in have:
                return
            ticks[iid] = on
            t2.item(iid, image=boxes[on])

        def set_all(on):
            for iid in ticks:
                mark(iid, on)
            label()

        def click2(event):
            iid = t2.identify_row(event.y)
            if iid in ticks and t2.identify_column(event.x) == "#0" and event.x < 44:
                mark(iid, not ticks[iid])
                label()
                return "break"

        def stop2():
            if heard:
                import winsound
                winsound.PlaySound(None, 0)
                heard.clear()
                play2.configure(text="Play")

        def play_track():
            if heard:
                return stop2()
            sel = t2.selection()
            if not sel:
                return note2.configure(text="Pick a song to play.")
            tr = items[sel[0]]
            note2.configure(text="Getting it ready…")
            out = queue.Queue()

            def go():
                try:
                    import discmusic
                    import tempfile
                    import wave
                    pcm, rate = discmusic.track_pcm(sound["path"], tr)
                    wav = os.path.join(tempfile.gettempdir(), "mvp05-music-preview.wav")
                    with wave.open(wav, "wb") as w:
                        w.setnchannels(pcm.shape[1])
                        w.setsampwidth(2)
                        w.setframerate(rate)
                        w.writeframes(pcm.tobytes())
                    out.put(wav)
                except Exception as e:
                    out.put(e)
            threading.Thread(target=go, daemon=True).start()

            def wait2():
                try:
                    got = out.get_nowait()
                except queue.Empty:
                    win.after(100, wait2)
                    return
                if isinstance(got, Exception):
                    return note2.configure(text=f"Couldn't play it: {got}")
                import winsound
                winsound.PlaySound(got, winsound.SND_FILENAME | winsound.SND_ASYNC)
                heard.append(1)
                play2.configure(text="Stop")
                note2.configure(text=f"Playing {tr['title']} from the disc.")
            win.after(100, wait2)

        def go_import():
            stop2()
            picked = [items[i] for i in t2.get_children() if ticks.get(i)]
            win.destroy()
            add_paths([("disc", sound["path"], tr) for tr in picked])
            say(f"Importing {len(picked)} song{'s' if len(picked) != 1 else ''} from {sound['game']}…", "#666")

        t2.bind("<Button-1>", click2)
        t2.bind("<space>", lambda e: (t2.selection() and (mark(t2.selection()[0], not ticks[t2.selection()[0]]),
                                                         label()), "break")[-1])
        play2.configure(command=play_track)
        go_btn.configure(command=go_import)
        win.protocol("WM_DELETE_WINDOW", lambda: (stop2(), win.destroy()))
        label()
        win.grab_set()

    def remove():
        r = rows.get(tree.selection()[0]) if tree.selection() else None
        if not r or r[0] != "mine":
            say("Pick one of your songs to remove (an MVP 05 song is deactivated with its checkbox).", "#8a5a00")
            return
        s = song(r[1])
        MU.remove(root, st, r[1])
        if save():
            refresh()
            say(f"Removed {s['title'] or s['source']}.")

    def play():
        import winsound
        if playing:
            winsound.PlaySound(None, 0)
            playing.clear()
            play_btn.configure(text="Play")
            say("")
            return
        r = rows.get(tree.selection()[0]) if tree.selection() else None
        if not r:
            say("Pick a song to play.", "#8a5a00")
            return
        say("Getting it ready…", "#666")

        def go():
            try:
                played.put(MU.preview(root, song(r[1]) if r[0] == "mine" else r[1]))
            except Exception as e:
                played.put(e)
        threading.Thread(target=go, daemon=True).start()
        frm.after(100, wait_play)

    def wait_play():
        try:
            got = played.get_nowait()
        except queue.Empty:
            frm.after(100, wait_play)
            return
        if isinstance(got, Exception):
            say(f"Couldn't play it: {got}", "#a33")
            return
        import winsound
        winsound.PlaySound(got, winsound.SND_FILENAME | winsound.SND_ASYNC)
        playing.append(1)
        play_btn.configure(text="Stop")
        say("Playing it as the game will.", "#666")

    def open_folder():
        os.makedirs(MU.music_dir(root), exist_ok=True)
        if os.name == "nt":
            os.startfile(MU.music_dir(root))

    import dragdrop
    if dragdrop.accept(frm, add_paths):
        hint.configure(text="Or drag songs onto this tab.")
    frm.bind("<Map>", lambda _: (names.__setitem__(slice(None), MU.originals(root)), refresh()), add="+")
    if st["songs"] or not all(st["originals"]):
        try:
            MU.write(root, st)  # (a list from before the switch went: what the game reads, as the ticks say)
        except OSError:
            pass
    refresh()


def tools_tab(tabs, root, tk, ttk):
    """Tools: a list of them, each opening on its own page here, with a way back to the list."""
    outer = ttk.Frame(tabs, padding=12)
    tabs.add(outer, text="Tools")
    outer.columnconfigure(0, weight=1)
    home = ttk.Frame(outer)
    home.columnconfigure(0, weight=1)
    ttk.Label(home, text="Tools", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
    ttk.Label(home, foreground="#666", wraplength=560, justify="left", text=(
        "Pick a tool to open it. The Save Editor's Budget, Team Changer, Playoffs Editor and Standings Projector are "
        "also in the game: F10, or Back + Start (Z + Start on GameCube).")).grid(
        row=1, column=0, columnspan=2, sticky="w", pady=(0, 10))
    tools = [
        ("Dynasty/Roster/Owner Save Editor", "Edit a dynasty, roster or owner mode save: players, contracts, "
                                             "lineups, trades, free agents, budget, playoffs, standings and the "
                                             "team you control.",
         save_editor_tool),
        ("Dynasty Adjustments", "Pitchers' rest, energy, injuries, playing time, chemistry, player development, "
         "aging, retirement, contracts, budgets, rookies and simulated games.",
         adjustments_tool("Dynasty", "Dynasty Adjustments",
                          "Changes to how a dynasty runs, built into MVP05-Plus. Your game files stay as they "
                          "are.", DYNASTY_SECTIONS)),
        ("Play in MVP 06", "Your dynasty's games played in MVP 06, with the season kept here.", play06_tool),
        ("Draft Class", "College players from an MVP 06 save as your dynasty's draft class.", draft_class_tool),
        ("Gameplay Adjustments", "Contact, power, hot and cold zones, CPU pitchers' pace, tired pitchers' injuries, "
         "blown calls and arguments.",
         adjustments_tool("Gameplay", "Gameplay Adjustments",
                          "Changes to how games play, in every mode, built into MVP05-Plus. Your game files stay as "
                          "they are.", GAMEPLAY_SECTIONS)),
        ("Console Patcher", "Puts a schedule, your Dynasty and Gameplay Adjustments and your mods into a GameCube, "
         "Xbox or PS2 copy of the game.", console_patcher_tool),
    ]
    pages = {}

    def open_tool(i):
        name, _, build = tools[i]
        if i not in pages:
            page = ttk.Frame(outer)
            page.columnconfigure(0, weight=1)
            ttk.Button(page, text="\u2039 All tools", command=show_home).grid(row=0, column=0, sticky="w",
                                                                           pady=(0, 8))
            body = ttk.Frame(page)
            body.grid(row=1, column=0, sticky="nwe")
            pages[i] = (page, build(body, root, tk, ttk))
        home.grid_remove()
        for j, (pg, _) in pages.items():
            if j != i:
                pg.grid_remove()
        page, refresh = pages[i]
        page.grid(row=0, column=0, sticky="nwe")
        if refresh:
            refresh()

    def show_home():
        for pg, _ in pages.values():
            pg.grid_remove()
        home.grid(row=0, column=0, sticky="nwe")

    for i, (name, about, _) in enumerate(tools):
        r = 2 + i * 2
        ttk.Separator(home).grid(row=r, column=0, columnspan=2, sticky="we")
        box = ttk.Frame(home, padding=(0, 5))
        box.grid(row=r + 1, column=0, sticky="we")
        ttk.Label(box, text=name, font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(box, text=about, foreground="#555", wraplength=470, justify="left").grid(row=1, column=0,
                                                                                         sticky="w")
        ttk.Button(home, text="Open", command=lambda i=i: open_tool(i)).grid(row=r + 1, column=1, sticky="e",
                                                                           padx=(12, 0))
    ttk.Separator(home).grid(row=2 + len(tools) * 2, column=0, columnspan=2, sticky="we")
    show_home()


CONSOLE_FOLDER = "console patcher"  # beside the game: what was edited for the console copy alone
PT_CUSTOM_KEYS = ("playing_time_custom_1", "playing_time_custom_2", "playing_time_custom_3", "playing_time_custom_4",
                  "playing_time_custom_ace", "playing_time_custom_starter", "playing_time_custom_spot",
                  "playing_time_custom_relief")
# the Dynasty Adjustments a console can't take
PLUS_ONLY = ("contract_prices", "award_full_season", "happiness_debug", "prog_fix_slips", "prog_equal",
             "prog_playing_time", "top_ratings", "sim_hitting", "sim_cpu_bonus_off")


def console_items(group):
    """a TWEAKS group's settings as a console takes them: MVP05-Plus's alone left out, and only the choices that work"""
    out = []
    for key, title, text, choices in TWEAKS[group]:
        if key in PLUS_ONLY:
            continue
        if key == "pitcher_recovery":
            choices = {"MVP 05 Default: ready two days after a start": 100, "50%: a five-man rotation": 50}
        elif key == "cpu_rest":
            choices = {n: v for n, v in choices.items() if v in (0, 1)}
        out.append((key, title, text, choices))
    return out


def console_settings(root, group):
    """(the settings the Console Patcher uses for a group, whether they were edited for the console copy): MVP05-Plus's
    own, or the ones in the console patcher folder"""
    import settings as ST
    keys = [it[0] for it in console_items(group)] + (list(PT_CUSTOM_KEYS) if group == "Dynasty" else [])
    mine = {k: v for k, v in ST.read(os.path.join(root, CONSOLE_FOLDER)).items() if k in keys}
    if not mine:
        return ST.read(root), False
    return dict(mine, award_full_season=False), True  # (nothing MVP05-Plus alone can do is in an edited set)


def console_start(root, group):
    """MVP05-Plus's values for a group, as a console takes them, to start editing from"""
    import settings as ST
    st, out = ST.read(root), {}
    for key, _title, _text, choices in console_items(group):
        v = st.get(key, default_choice(choices, key))
        out[key] = v if isinstance(choices, Slider) or v in choices.values() else default_choice(choices, key)
    if group == "Dynasty":
        out.update({k: st[k] for k in PT_CUSTOM_KEYS if k in st})
    return out


def console_forget(root, group):
    """back to the same as MVP05-Plus: the group's console values taken out"""
    import settings as ST
    d = os.path.join(root, CONSOLE_FOLDER)
    drop = {it[0] for it in TWEAKS[group]} | (set(PT_CUSTOM_KEYS) if group == "Dynasty" else set())
    left = {k: v for k, v in ST.read(d).items() if k not in drop}
    p = os.path.join(d, ST.FILE)
    if os.path.isfile(p):
        os.remove(p)
    if left:
        ST.write(d, left)


def console_mods(root, chosen=None):
    """the mods picked for the console copy alone ([names]), or None: the ones that are on in MVP05-Plus. chosen: saved
    (False: back to MVP05-Plus's)"""
    p = os.path.join(root, CONSOLE_FOLDER, "mods.json")
    if chosen is None:
        try:
            with open(p, encoding="utf-8") as f:
                got = json.load(f)
            return [n for n in got if isinstance(n, str)] if isinstance(got, list) else None
        except (OSError, ValueError):
            return None
    if chosen is False:
        if os.path.isfile(p):
            os.remove(p)
        return None
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".part", "w", encoding="utf-8") as f:
        json.dump(chosen, f)
    os.replace(p + ".part", p)
    return chosen


def console_edit_window(parent, root, tk, ttk, group, changed):
    """Edit... beside Dynasty or Gameplay Adjustments: that page, for the console copy alone"""
    import settings as ST
    d = os.path.join(root, CONSOLE_FOLDER)
    name = f"{group} Adjustments"
    if not console_settings(root, group)[1]:
        os.makedirs(d, exist_ok=True)
        ST.write(d, console_start(root, group))
    w = tk.Toplevel(parent.winfo_toplevel())
    w.title(f"{name} for the console copy")
    w.transient(parent.winfo_toplevel())
    w.resizable(False, False)
    f = ttk.Frame(w, padding=14)
    f.grid()
    adjustments_tool(group, name, "Only for the console copy: MVP05-Plus keeps its own. Starts as yours are in "
                     "MVP05-Plus.", DYNASTY_SECTIONS if group == "Dynasty" else GAMEPLAY_SECTIONS,
                     only=console_items(group), on_save=changed)(f, d, tk, ttk)
    bar = ttk.Frame(w, padding=(14, 0, 14, 14))
    bar.grid(row=1, column=0, sticky="w")

    def close():
        # (left as MVP05-Plus has them: it goes on following MVP05-Plus)
        mine, start = ST.read(d), console_start(root, group)
        if all(mine.get(k) == v for k, v in start.items()):
            console_forget(root, group)
        w.destroy()
        changed()

    def same():
        console_forget(root, group)
        w.destroy()
        changed()
    ttk.Button(bar, text="Close", command=close).pack(side="left")
    ttk.Button(bar, text="Same as MVP05-Plus", command=same).pack(side="left", padx=(6, 0))
    w.protocol("WM_DELETE_WINDOW", close)
    w.grab_set()
    centre(w)


def console_mods_window(parent, root, tk, ttk, changed):
    """Edit... beside Mods: which of the installed mods go into the console copy, on in MVP05-Plus or not"""
    import mods as MD
    items = MD.read_list(root)
    picked = console_mods(root)
    on = {n: (n in picked if picked is not None else o) for n, o in items}
    w = tk.Toplevel(parent.winfo_toplevel())
    w.title("Mods for the console copy")
    w.transient(parent.winfo_toplevel())
    w.resizable(False, False)
    f = ttk.Frame(w, padding=14)
    f.grid()
    ttk.Label(f, foreground="#666", wraplength=460, justify="left", text=(
        "Tick the mods to put in the console copy. MVP05-Plus keeps its own. When two change the same file, the higher "
        "one in the list is used." if items else "No mods yet: add them in the Mods tab. They can stay off there.")).grid(
        row=0, column=0, sticky="w", pady=(0, 8))
    tree = ttk.Treeview(f, columns=("types",), show="tree headings", height=min(12, max(4, len(items))),
                        selectmode="browse")
    tree.heading("#0", text="Mod")
    tree.heading("types", text="File type")
    tree.column("#0", width=280, anchor="w")
    tree.column("types", width=180, anchor="w")
    boxes = _checkbox_images(tk)
    tree._boxes = boxes  # (kept, or Tk drops the images)
    if items:
        tree.grid(row=1, column=0, sticky="we")
    names = {}
    for n, _o in items:
        names[tree.insert("", "end", text="  " + n, image=boxes[on[n]], values=(MD.summary(root, n)[0],))] = n

    def toggle(iid):
        if iid in names:
            n = names[iid]
            on[n] = not on[n]
            tree.item(iid, image=boxes[on[n]])
            try:
                console_mods(root, [m for m, _o in items if on[m]])
            except OSError as e:
                from tkinter import messagebox
                messagebox.showerror("Mods for the console copy", f"Not saved: {e}.", parent=w)
            changed()

    def click(e):  # on a row's checkbox, as in Mods
        iid = tree.identify_row(e.y)
        if iid and tree.identify_column(e.x) == "#0" and (
                "image" in str(tree.identify_element(e.x, e.y)).lower() or e.x < 40):
            toggle(iid)
            return "break"
    tree.bind("<Button-1>", click)
    tree.bind("<space>", lambda _: (toggle(tree.focus()), "break")[1])

    def close():
        if console_mods(root) is not None and all(on[n] == o for n, o in items):
            console_mods(root, False)
        w.destroy()
        changed()

    def same():
        console_mods(root, False)
        w.destroy()
        changed()
    bar = ttk.Frame(f)
    bar.grid(row=2, column=0, sticky="w", pady=(10, 0))
    ttk.Button(bar, text="Close", command=close).pack(side="left")
    ttk.Button(bar, text="Same as MVP05-Plus", command=same).pack(side="left", padx=(6, 0))
    w.protocol("WM_DELETE_WINDOW", close)
    w.grab_set()
    centre(w)


def play06_tool(frm, root, tk, ttk):
    """Dynasty games played in MVP 06 (play06.py): on or off, and which MVP06-Plus"""
    import play06 as P6
    from tkinter import filedialog
    frm.columnconfigure(0, weight=1)
    ttk.Label(frm, text="Play in MVP 06", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
    ttk.Label(frm, foreground="#666", wraplength=560, justify="left", text=(
        "Pick your pitcher and lineup in your dynasty, press Play, and the game opens in MVP 06. When it's over, its box "
        "score goes into your season here. Big league games only: farm club games are played here.")).grid(
        row=1, column=0, sticky="w", pady=(2, 10))
    on = tk.BooleanVar(value=bool(P6.folder(root)))
    ttk.Checkbutton(frm, text="Play my dynasty's games in MVP 06", variable=on, command=lambda: turn()).grid(
        row=2, column=0, sticky="w")
    row = ttk.Frame(frm)
    row.grid(row=3, column=0, sticky="w", pady=(6, 0))
    ttk.Button(row, text="MVP06-Plus folder\u2026", command=lambda: choose()).pack(side="left")
    where = ttk.Label(row, foreground="#555")
    where.pack(side="left", padx=(8, 0))
    note = ttk.Label(frm, wraplength=560, justify="left")
    note.grid(row=4, column=0, sticky="w", pady=(8, 0))

    def show(text="", colour="#a33"):
        there = P6.folder(root) or launcher_option(root, "mvp06_folder", "")
        where.configure(text=there)
        on.set(bool(P6.folder(root)))
        bad = P6.problem(P6.folder(root)) if on.get() else None
        note.configure(text=text or bad or ("On." if on.get() else ""), foreground=colour if text or bad else "#2a7a2a")

    def choose():
        there = filedialog.askdirectory(parent=frm, title="Your MVP06-Plus folder",
                                        initialdir=launcher_option(root, "mvp06_folder", "") or None)
        if there:
            use(os.path.normpath(there))

    def use(there):
        bad = P6.problem(there)
        if bad:
            return show(bad)
        set_launcher_option(root, "mvp06_folder", there)
        P6.set_folder(root, there)
        show()

    def turn():
        if not on.get():
            P6.set_folder(root, "")
            return show()
        there = launcher_option(root, "mvp06_folder", "")
        use(there) if there else choose()
        show(note.cget("text") if not P6.folder(root) else "")

    show()
    return show


def draft_class_tool(frm, root, tk, ttk):
    """Draft Class (draft05.py): the juniors and seniors of an MVP 06 save for a dynasty's winters; the game puts them
    in its rookies' places (src/common/draft_class.h)."""
    import draft05 as DC
    import windups06
    DC.mod06 = lambda field: windups06.installed(root, field)
    import saves05 as S
    from tkinter import filedialog, messagebox

    frm.columnconfigure(0, weight=1)
    ttk.Label(frm, text="Draft Class", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
    ttk.Label(frm, foreground="#666", wraplength=580, justify="left", text=(
        "The juniors and seniors of an MVP 06 save become your dynasty's draft class, the best first, with ratings "
        "fitted to MVP 05's rookies. MVP05-Plus only.\n\n"
        "1.  Pick your dynasty, then any MVP 06 dynasty or roster save. There's nothing to export from MVP 06.\n"
        "2.  Press Use this class any time before the winter's Retirements step, with the game closed.\n"
        "3.  Play on. About 330 come in each winter until they run out, then MVP 05's rookies are back.\n\n"
        "Pick a newer MVP 06 save any winter; players already drafted aren't used twice.")).grid(
        row=1, column=0, sticky="w", pady=(2, 8))
    pick = ttk.Frame(frm)
    pick.grid(row=2, column=0, sticky="w")
    ttk.Label(pick, text="Dynasty").grid(row=0, column=0, sticky="w")
    mine = ttk.Combobox(pick, state="readonly", width=34)
    mine.grid(row=0, column=1, sticky="w", padx=(10, 0), pady=2)
    ttk.Label(pick, text="MVP 06 save").grid(row=1, column=0, sticky="w")
    theirs = ttk.Combobox(pick, state="readonly", width=34)
    theirs.grid(row=1, column=1, sticky="w", padx=(10, 0), pady=2)
    ttk.Button(pick, text="MVP06-Plus folder\u2026", command=lambda: choose()).grid(row=1, column=2, sticky="w",
                                                                                 padx=(8, 0))
    bar = ttk.Frame(frm)
    bar.grid(row=3, column=0, sticky="w", pady=(8, 0))
    use_b = ttk.Button(bar, text="Use this class", state="disabled", command=lambda: use())
    use_b.pack(side="left")
    off_b = ttk.Button(bar, text="Remove", state="disabled", command=lambda: remove())
    off_b.pack(side="left", padx=(6, 0))
    note = ttk.Label(frm, text="", foreground="#555", wraplength=580, justify="left")
    note.grid(row=4, column=0, sticky="w", pady=(6, 4))
    lst = ttk.Frame(frm)
    lst.grid(row=5, column=0, sticky="w")
    tree = ttk.Treeview(lst, columns=("n", "player", "pos", "college", "year", "bt"), show="headings", height=13,
                        selectmode="browse")
    for c, t, w in (("n", "#", 44), ("player", "Player", 170), ("pos", "Pos", 40), ("college", "College", 170),
                    ("year", "Year", 60), ("bt", "B/T", 40)):
        tree.heading(c, text=t, anchor="w")
        tree.column(c, width=w, anchor="w", stretch=False)
    scroll = ttk.Scrollbar(lst, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    tree.pack(side="left")
    scroll.pack(side="left", fill="y")
    st = {"mine": [], "theirs": [], "class": None, "from": ""}

    def say(text, colour="#555"):
        note.configure(text=text, foreground=colour)

    def dynasty():
        i = mine.current()
        return st["mine"][i] if 0 <= i < len(st["mine"]) else None

    def show(people):
        tree.delete(*tree.get_children())
        for n, p in enumerate(people, 1):
            tree.insert("", "end", values=(n, f"{p['first']} {p['last']}", DC.POSITIONS[p["position"]], p["college"],
                                           DC.YEARS[p["year"]], "RLS"[p["bats"]] + "/" + "RL"[p["throws"]]))

    def now(*_):
        """the dynasty's class as it stands"""
        st["class"] = None
        theirs.set("")
        use_b.configure(state="disabled")
        d = dynasty()
        try:
            c = DC.current(root, d["id"]) if d else None
        except (OSError, ValueError, KeyError):
            c = None
        off_b.configure(state="normal" if c else "disabled")
        show(c["players"] if c else [])
        if not d:
            say("There's no dynasty in the game yet.")
        elif c:
            say(f"{d['name']}'s class: {len(c['players']):,} players from {c['source']}"
                + (f", {c['used']:,} already drafted." if c["used"] else "."), "#2a7a2a")
        else:
            say(f"{d['name']} has MVP 05's own rookies. Pick an MVP 06 save for its class.")

    def found():
        folder = launcher_option(root, "mvp06_folder", "")
        st["theirs"] = DC.saves06(folder) if folder else []
        theirs.configure(values=[f"{s['name']}  ({s['kind']})" for s in st["theirs"]])
        return folder

    def choose():
        folder = filedialog.askdirectory(parent=frm, title="Your MVP06-Plus folder, or an MVP 06 save's",
                                         initialdir=launcher_option(root, "mvp06_folder", "") or None)
        if not folder:
            return
        if not DC.saves06(folder):
            return say("There are no MVP 06 saves in that folder. A PS2 save has to be converted in MVP06-Plus first.",
                       "#a33")
        set_launcher_option(root, "mvp06_folder", folder)
        found()
        theirs.current(0)
        preview()

    def preview(*_):
        i = theirs.current()
        if not 0 <= i < len(st["theirs"]):
            return
        s = st["theirs"][i]
        try:
            st["class"], st["from"] = DC.read06(s["path"]), s["name"]
        except DC.DraftError as e:
            return say(f"{s['name']}: {e}.", "#a33")
        d = dynasty()
        gone = {u["id"] for u in DC.used(root, d["id"])} if d else set()
        left = [p for p in st["class"] if p["id"] not in gone]
        show(left)
        use_b.configure(state="normal" if d and left else "disabled")
        say(f"{len(left):,} juniors and seniors. A winter takes about 330."
            + (f" Already drafted: {len(st['class']) - len(left):,}." if len(left) < len(st["class"]) else ""))

    def use():
        d = dynasty()
        if not d or not st["class"]:
            return
        try:
            DC.set_class(root, d["id"], st["class"], st["from"])
        except OSError as e:
            return say(f"Not saved: {e}", "#a33")
        now()

    def remove():
        d = dynasty()
        if d and messagebox.askyesno("Draft Class", f"Go back to MVP 05's own rookies in {d['name']}? Players already "
                                     "drafted stay.", parent=frm):
            DC.remove(root, d["id"])
            now()

    def refresh():
        was = (dynasty() or {}).get("id")
        st["mine"] = [s for s in S.list_saves(root) if s["type"] in ("Dynasty", "Owner Mode")]
        mine.configure(values=[f"{s['name']}  ({s['type']})" for s in st["mine"]])
        if st["mine"]:
            mine.current(next((i for i, s in enumerate(st["mine"]) if s["id"] == was), 0))
        found()
        now()

    mine.bind("<<ComboboxSelected>>", now)
    theirs.bind("<<ComboboxSelected>>", preview)
    refresh()
    return refresh


def console_patcher_tool(frm, root, tk, ttk):
    """Console Patcher (consolepatch.py): a schedule, the season's length and the Dynasty Adjustments a console can
    take, written into a copy of a console disc (or an Xbox game folder, where it is)."""
    import consolepatch as CP
    import schedules as S
    import settings as ST
    D = discs
    from tkinter import filedialog, messagebox

    frm.columnconfigure(0, weight=1)
    ttk.Label(frm, text="Console Patcher", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
    ttk.Label(frm, foreground="#666", wraplength=580, justify="left", text=(
        "Makes a patched copy of your GameCube, Xbox or PS2 game, for the console or an emulator. Your original disc "
        "image isn't changed. Pick your game, then what to put in it.")).grid(row=1, column=0, sticky="w", pady=(2, 8))
    pick = ttk.Frame(frm)
    pick.grid(row=2, column=0, sticky="w")
    ttk.Button(pick, text="Choose a disc image...", command=lambda: choose(False)).pack(side="left")
    ttk.Button(pick, text="Choose an Xbox folder...", command=lambda: choose(True)).pack(side="left", padx=(6, 0))
    found = ttk.Label(pick, text="", foreground="#555")
    found.pack(side="left", padx=(10, 0))

    seen = ttk.Label(frm, text="", foreground="#a60", wraplength=580, justify="left")
    seen.grid(row=3, column=0, sticky="w")
    seen.grid_remove()
    row = ttk.Frame(frm)
    row.grid(row=4, column=0, sticky="w", pady=(10, 0))
    ttk.Button(row, text="Use my MVP05-Plus setup\u2026", command=lambda: plus_setup()).grid(
        row=0, column=0, sticky="w", pady=(0, 10))
    ttk.Label(row, text="Season Schedule", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w")
    sched = ttk.Combobox(row, state="readonly", width=58)
    sched.grid(row=2, column=0, sticky="w", pady=(2, 0))
    blurb = ttk.Label(row, foreground="#555", wraplength=560, justify="left")
    blurb.grid(row=3, column=0, sticky="w", pady=(2, 0))
    sbar = ttk.Frame(row)
    sbar.grid(row=4, column=0, sticky="w", pady=(4, 0))
    ttk.Button(sbar, text="Create a schedule\u2026", command=lambda: make_schedule(frm, root, tk, ttk, added)).pack(
        side="left")
    ttk.Button(sbar, text="Import a schedule\u2026", command=lambda: added(import_a_schedule(
        frm, root, lambda t: say(f"Not imported: {t}", "#a33")))).pack(side="left", padx=(6, 0))
    goals = tk.BooleanVar(value=True)
    goals_c = ttk.Checkbutton(frm, variable=goals, text="Dynasty goals scaled to the season")
    goals_c.grid(row=5, column=0, sticky="w", pady=(4, 0))
    mods_v = tk.BooleanVar(value=True)
    mrow = ttk.Frame(frm)
    mrow.grid(row=6, column=0, sticky="w", pady=(4, 0))
    mods_c = ttk.Checkbutton(mrow, variable=mods_v, text="Mods")
    mods_c.pack(side="left")
    ttk.Button(mrow, text="Edit\u2026", command=lambda: console_mods_window(frm, root, tk, ttk, refresh)).pack(
        side="left", padx=(8, 0))
    lists = {}
    for i_, (key_, name_) in enumerate((("dynasty", "Dynasty Adjustments"), ("gameplay", "Gameplay Adjustments"))):
        v_ = tk.BooleanVar(value=True)
        line_ = ttk.Frame(frm)
        line_.grid(row=7 + 2 * i_, column=0, sticky="w", pady=(4, 0))
        box_ = ttk.Checkbutton(line_, variable=v_, text=name_, command=lambda: refresh())
        box_.pack(side="left")
        ttk.Button(line_, text="Edit\u2026", command=lambda g=name_.split()[0]: console_edit_window(
            frm, root, tk, ttk, g, refresh)).pack(side="left", padx=(8, 0))
        list_ = ttk.Label(frm, text="", foreground="#555", wraplength=560, justify="left")
        list_.grid(row=8 + 2 * i_, column=0, sticky="w", padx=(22, 0))
        lists[key_] = (v_, box_, name_, list_)
    share = tk.BooleanVar(value=False)
    ttk.Checkbutton(frm, variable=share, text="Also make a patch file (.xdelta) to share").grid(
        row=11, column=0, sticky="w", pady=(8, 0))
    bar = ttk.Frame(frm)
    bar.grid(row=12, column=0, sticky="w", pady=(10, 0))
    go_b = ttk.Button(bar, text="Patch", state="disabled", command=lambda: run())
    go_b.pack(side="left")
    ttk.Button(bar, text="Apply a patch file...", command=lambda: apply_file()).pack(side="left", padx=(6, 0))
    back_b = ttk.Button(bar, text="Put the folder back", command=lambda: restore())
    note = ttk.Label(frm, text="", wraplength=580, justify="left")
    note.grid(row=13, column=0, sticky="w", pady=(8, 0))
    state = {"path": None, "platform": None, "busy": False, "files": set()}
    entries, off = [], {}

    def say(text, colour="#555"):
        frm.after(0, lambda: note.configure(text=text, foreground=colour))

    def adjustments(st=None, short=None):
        """the Dynasty Adjustments: (options, what goes in, what stays out, what needs a shorter schedule), for this
        platform: MVP05-Plus's, or the ones edited for the console copy (or st, with a short season or not)"""
        st = console_settings(root, "Dynasty")[0] if st is None else st
        short = short_season() if short is None else short
        take = CP.available(state["platform"]) if state["platform"] else CP.OPTIONS["xbox"]
        o, yes, no, later = {}, [], [], []

        def offer(key, value, text, ok=True):
            if not ok:
                no.append(text)
            elif key in take:
                o[key] = value
                yes.append(text)
            else:
                no.append(text)

        def num(key, default):  # (a value typed into the settings file that isn't a number: the default)
            try:
                return int(st.get(key, default))
            except (TypeError, ValueError):
                return default
        pr = num("pitcher_recovery", 100)
        if pr != 100:
            offer("five_man", True, "Pitchers' rest 50%", ok=pr == 50)
            if pr != 50:
                no[-1] = f"Pitchers' rest {pr}% (only 50% works on a console)"
        rm = num("cpu_rest_max", 2)
        if rm != 2:
            offer("rest_max", rm, f"CPU rests a game: {rm}")
        cr = num("cpu_rest", 0)
        if cr == 1:
            offer("cpu_rest_fix", True, "CPU resting: less late in the season")
        elif cr:
            no.append("CPU resting: " + ("more rest" if cr == 2 else "never"))
        tr = num("dynasty_trainer", 35)
        if 40 <= tr <= 100:
            offer("trainer", tr, "Trainers: off" if tr == 70 else f"Trainers rated {tr}")
        bg = num("cpu_budget_growth", 60)
        if bg != 60:
            offer("budget_growth", bg, f"CPU budgets ${bg / 10:g}M")
        er = num("energy_recovery", 30)
        if er != 30:
            offer("energy_recovery", er, f"Energy recovery +{er}")

        def on(key):
            return str(st.get(key, False)).lower() in ("true", "1", "yes")
        eu = num("energy_use", 100)
        if eu != 100:
            offer("energy_use", eu, f"Energy use {eu}%")
        et = num("energy_tired", 60)
        if et != 60:
            offer("energy_tired", et, f"Tired below {et}")
        il = num("injury_length", 100)
        if il != 100:
            offer("injury_length", il, f"Injury length {il}%")
        if on("injury_season"):
            if short:
                offer("injury_season", True, "Short-season injuries")
            else:
                later.append("Short-season injuries")
        import news05 as N_
        ph = num("playing_time_hitters", 100)
        marks = N_.HITTER_MARKS.get(ph) if ph else None
        if ph == 0 and all(num(k, 0) for k in N_.PT_CUSTOM_HIT):
            marks = tuple(num(k, 0) / 100 for k in N_.PT_CUSTOM_HIT)
        if marks and tuple(marks) != N_.PA_MARKS:
            offer("pt_hitters", tuple(marks), "Hitters' playing time")
        pp = num("playing_time_pitchers", 100)
        base = CP.PT_PITCH
        rows = None
        if pp == 0 and all(num(k, 0) for k in N_.PT_CUSTOM_PIT):
            cp = [min(num(k, 0), 255) for k in N_.PT_CUSTOM_PIT]
            rows = [max(1, min(255, int(base[9 * r + c] * cp[r] / base[9 * r + 2] + 0.5))) for r in range(4)
                    for c in range(9)]
        elif pp and pp != 100:
            pp = max(25, min(200, pp))
            rows = [max(1, min(255, int(v * pp / 100 + 0.5))) for v in base]
        if rows and tuple(rows) != base:
            offer("pt_pitchers", rows, "Pitchers' playing time")
        for key, default, text in (("dev_speed", 100, "Player development"), ("aging", 100, "Aging"),
                                   ("retirement", 100, "Retirement"), ("resign_chance", 100, "Re-signing")):
            v = num(key, default)
            if v != default:
                offer(key, v, f"{text} {v}%" if key != "resign_chance" else f"{text} {v - 100:+d} points")
        bal = num("dev_balance", 100)
        if bal != 100 and 70 <= bal <= 130:
            offer("dev_balance", bal, f"League balance, {'pitchers' if bal > 100 else 'hitters'} +{abs(bal - 100)}%")
        rq = num("rookie_quality", 0)
        if rq in (1, 2, 3):
            offer("rookie_quality", rq, "Rookies")
        if on("rookie_pitches"):
            offer("rookie_pitches", True, "Rookies' pitches")
        title = {it[0]: it[1] for g in TWEAKS.values() for it in g}
        ch = num("chemistry_effect", 100)
        if ch != 100:
            offer("chemistry", ch, f"{title.get('chemistry_effect', 'Team chemistry')} {ch}%")
        cl = num("playing_time_closers", 20)
        if cl and cl != 20:
            offer("closers", cl, f"{title.get('playing_time_closers', 'Closers')} {cl / 100:.2f}")
        for key, default in (("contract_prices", 100), ("sim_hitting", 100), ("top_ratings", 100)):
            if num(key, default) not in (default, 0):
                no.append(title.get(key, key))
        for key in ("award_full_season", "prog_fix_slips", "prog_equal", "prog_playing_time", "sim_cpu_bonus_off"):
            if on(key) if key != "award_full_season" else str(st.get(key, True)).lower() not in ("false", "0"):
                no.append(title.get(key, key))
        return o, yes, no, later

    def short_season():
        i = sched.current()
        return 0 < i < len(entries) and (entries[i].get("games") or 162) < 162

    def offer_tick(box, var, some, text=None):
        """a check box with nothing to put in is off and grey; it's ticked again when there's something"""
        was = off.get(box, False)
        off[box] = not some
        if not some:
            var.set(False)
        elif was:
            var.set(True)
        box.configure(state="normal" if some else "disabled", **({"text": text} if text else {}))

    def gameplay(st=None):
        """the Gameplay Adjustments: (datafile.txt's changes, what they are)"""
        import tuning05 as TU
        st = console_settings(root, "Gameplay")[0] if st is None else st
        yes = []
        for key, title, _about, bar_ in TWEAKS["Gameplay"]:
            v = bar_.keep(st.get(key, bar_.default))
            if v != bar_.default:
                yes.append(f"{title} {bar_.short(v)}")
        return TU.gameplay_edits(st), yes

    def show_list(key, yes, no=(), later=()):
        v, box, name, line = lists[key]
        offer_tick(box, v, bool(yes), name + (
            " (edited for the console copy)" if console_settings(root, name.split()[0])[1] else "") + (
            "" if yes or no or later else ": all at MVP 05 Default"))
        out = ([", ".join(yes) + "."] if yes and v.get() else []) + (
            ["MVP05-Plus only: " + ", ".join(no) + "."] if no else []) + (
            ["Needs a season under 162 games: " + ", ".join(later) + "."] if later else [])
        line.configure(text="\n".join(out))
        (line.grid if out else line.grid_remove)()

    def refresh(*_):
        cat = S.catalog(root)
        first = next((e for e in cat if e["id"] == S.ORIGINAL), None)
        names = [schedule_label(first) if first else "162 games"]  # (the disc's own, left as it is)
        entries[:] = [first]
        for e in cat:
            if e["id"] == S.ORIGINAL:
                continue
            entries.append(e)
            names.append(schedule_label(e))
        mf = CP.mod_files(root, console_mods(root))
        on_disc = [k for k in mf if not state["files"] or k in state["files"]]
        plat = state["platform"]
        n = len(on_disc)
        own = " (edited for the console copy)" if console_mods(root) is not None else ""
        offer_tick(mods_c, mods_v, n, "Mods" + own + (
            ": none are on" if not mf else ": this disc has none of their files" if not n else
            f": {n} file{'' if n == 1 else 's'} from " + ", ".join(sorted({mf[k][1] for k in on_disc}, key=str.lower)[:4])
            + (" and more" if len({mf[k][1] for k in on_disc}) > 4 else "") + (
                f". Art and models may not work on {CP.NAMES[plat]}" if plat in ("gamecube", "ps2") else "")))
        cur = sched.get()
        sched.configure(values=names)
        sched.set(cur if cur in names else names[0])
        e = entries[sched.current()] if 0 <= sched.current() < len(entries) else None
        blurb.configure(text=(e.get("short") or e.get("about", "")) if e and e.get("kind") != "imported" else "")
        offer_tick(goals_c, goals, short_season())  # (nothing to scale for a full season)
        show_list("dynasty", *adjustments()[1:])
        show_list("gameplay", gameplay()[1])
        go_b.configure(state="normal" if state["path"] and not state["busy"] else "disabled")

    def plus_setup():
        """Use my MVP05-Plus setup: what it would put in this copy, listed first; Use this sets the page to it"""
        try:
            sid = S.current(root)
        except Exception:
            sid = None
        i = next((n for n, e in enumerate(entries) if e and e["id"] == sid), None)
        e = entries[i] if i is not None else None
        short = (e.get("games") or 162) < 162 if e else short_season()  # (with none to read, the page's stays)
        plus = ST.read(root)
        _o, yes, no, later = adjustments(plus, short)
        mf = CP.mod_files(root)
        mods_ = list(dict.fromkeys(mf[k][1] for k in mf if not state["files"] or k in state["files"]))
        lines = [("Season Schedule", schedule_label(e) if e else "yours was changed outside the Launcher: pick one on "
                                                                 "the page" if S.find_big(root) else
                  "the one picked on the page (no game installed here to read yours from)"),
                 ("Dynasty goals", "scaled to the season" if short else "as the game has them"),
                 ("Mods", ", ".join(mods_[:12]) + (f" and {len(mods_) - 12} more" if len(mods_) > 12 else "") if mods_
                  else "none are on" if not mf else "this disc has none of their files"),
                 ("Dynasty Adjustments", ", ".join(yes) or (
                     "none that work on a console" if no or later else "all at MVP 05 Default")),
                 ("Gameplay Adjustments", ", ".join(gameplay(plus)[1]) or "all at MVP 05 Default")]
        if no or later:
            lines.append(("Not used", ", ".join([f"{x} (MVP05-Plus only)" if "(" not in x else x for x in no] + [
                f"{x} (needs a season under 162 games)" for x in later])))
        w = tk.Toplevel(frm.winfo_toplevel())
        w.title("Use my MVP05-Plus setup")
        w.transient(frm.winfo_toplevel())
        w.resizable(False, False)
        f = ttk.Frame(w, padding=14)
        f.grid()
        ttk.Label(f, text="This goes into the console copy:").grid(row=0, column=0, columnspan=2, sticky="w",
                                                                   pady=(0, 6))
        for n, (name, what) in enumerate(lines):
            ttk.Label(f, text=name, font=("Segoe UI", 9, "bold")).grid(row=1 + n, column=0, sticky="nw", pady=2)
            ttk.Label(f, text=what, wraplength=380, justify="left",
                      foreground="#888" if name == "Not used" else "#444").grid(row=1 + n, column=1, sticky="w",
                                                                               padx=(14, 0), pady=2)
        edited = [t for t, own in (("Mods", console_mods(root) is not None),
                                   ("Dynasty Adjustments", console_settings(root, "Dynasty")[1]),
                                   ("Gameplay Adjustments", console_settings(root, "Gameplay")[1])) if own]
        if edited:
            ttk.Label(f, foreground="#a60", wraplength=520, justify="left", text=(
                "This replaces what you edited for the console copy: " + ", ".join(edited) + ".")).grid(
                row=20, column=0, columnspan=2, sticky="w", pady=(8, 0))

        def use():
            try:
                console_mods(root, False)
                console_forget(root, "Dynasty")
                console_forget(root, "Gameplay")
            except OSError as err:
                w.destroy()
                return say(f"Couldn't: {err}", "#a33")
            if e:
                sched.set(schedule_label(e))
            for v in (goals, mods_v, *(x[0] for x in lists.values())):
                v.set(True)  # (refresh turns off the ones with nothing to put in)
            w.destroy()
            refresh()
            say("Set to your MVP05-Plus setup. You can still change anything here for this copy.")
        bar_ = ttk.Frame(f)
        bar_.grid(row=21, column=0, columnspan=2, sticky="w", pady=(12, 0))
        ttk.Button(bar_, text="Use this", command=use).pack(side="left")
        ttk.Button(bar_, text="Cancel", command=w.destroy).pack(side="left", padx=(6, 0))
        w.grab_set()
        centre(w)

    def added(e):  # (a schedule just created or imported: picked here; MVP05-Plus keeps its own)
        if e:
            refresh()
            sched.set(schedule_label(e))
            refresh()

    sched.bind("<<ComboboxSelected>>", refresh)
    frm.bind("<Map>", refresh)  # (back from another tab: a schedule made there, a setting changed)

    def choose(folder):
        p = filedialog.askdirectory(title="The Xbox game folder (with default.xbe)") if folder else \
            filedialog.askopenfilename(title="An MVP Baseball 2005 disc image", filetypes=[
                ("Disc images", "*.iso *.gcm *.xiso"), ("All files", "*.*")])
        if not p:
            return
        try:
            platform = CP.detect(p)
            CP.open_target(p)[1].close()
        except (CP.PatchError, D.DiscError, OSError) as e:
            state.update(path=None, platform=None, files=set())
            seen.grid_remove()
            found.configure(text="")
            back_b.pack_forget()
            refresh()
            return say(f"Can't use that: {e}", "#a33")
        try:
            with CP.open_target(p)[1] as d:
                files = set(d.files())
        except (CP.PatchError, D.DiscError, OSError):
            files = set()
        state.update(path=p, platform=platform, files=files)
        rec = CP.read_record(p)
        if rec:
            seen.configure(text=f"Patched before ({rec.get('when', '?')}): " + "; ".join(rec.get("done", [])) +
                           ". " + ("Patching again starts from the folder's own files." if os.path.isdir(p) else
                                   "To change it, patch a copy of the original disc."))
            seen.grid()
        else:
            seen.grid_remove()
        shown = os.path.basename(os.path.normpath(p))
        found.configure(text=f"{CP.NAMES[platform]}: {shown}")
        if os.path.isdir(p):
            back_b.pack(side="left", padx=(6, 0))
        else:
            back_b.pack_forget()
        say("")
        refresh()

    def schedule_texts():
        i = sched.current()
        e = entries[i] if 0 < i < len(entries) else None  # (the first is the disc's own)
        if e is None:
            return None
        if e.get("shuffle"):
            import random
            with CP.open_target(state["path"])[1] as d:
                have = dict(S.read_big(d.read(CP.SCHEDULE)))
            rng = random.Random()
            return [S.shuffled(S.unpacked(have[n]), rng) for n in S.SEASON_FILES]
        return S.season_files(e)

    def run():
        p, platform = state["path"], state["platform"]
        if not p:
            return
        try:
            texts = schedule_texts()
        except Exception as e:
            return say(f"Couldn't read that schedule: {e}", "#a33")
        o = dict(adjustments()[0]) if lists["dynasty"][0].get() else {}
        o.update(schedule=texts, goals=goals.get())
        if mods_v.get():
            o["mods"] = CP.mod_files(root, console_mods(root))
        if lists["gameplay"][0].get():
            o["tuning"], o["tuning_what"] = gameplay()
        dest = None
        if not os.path.isdir(p):
            stem, ext = os.path.splitext(os.path.basename(p))
            dest = filedialog.asksaveasfilename(title="Save the patched copy as", initialdir=os.path.dirname(p),
                                                initialfile=f"{stem} (MVP05-Plus){ext}", defaultextension=ext)
            if not dest:
                return
        elif not messagebox.askyesno("Console Patcher", "The folder is patched where it is. Each file that changes "
                                     "is kept first as <name>.orig, and Put the folder back undoes it. Go on?",
                                     parent=frm):
            return
        state["busy"] = True
        go_b.configure(state="disabled")
        say("Copying the disc..." if dest else "Patching...")
        share_it = share.get()

        def step(done, total):
            say(f"Copying the disc... {done * 100 // max(total, 1)}%")

        def work():
            did = None
            why = ""
            try:
                did = CP.patch(p, dest, o, step)
                extra = ""
                if dest and share_it:
                    say("Making the patch file...")
                    pf = os.path.splitext(dest)[0] + ".xdelta"
                    CP.make_patch(p, dest, pf, lambda a, b: say(f"Making the patch file... {a * 100 // max(b, 1)}%"))
                    extra = f" Patch file: {os.path.basename(pf)} ({os.path.getsize(pf) / 2**20:.1f} MB)."
                say("Done: " + "; ".join(did) + "." + (f"\nSaved as {os.path.basename(dest)}." if dest else "") +
                    extra, "#2a6")
            except (CP.PatchError, D.DiscError, S.ScheduleError, OSError) as e:
                why = str(e)
            except Exception as e:  # (anything else: said, not lost in the thread)
                why = f"something went wrong ({type(e).__name__}: {e})"
            finally:
                if why and did is not None:  # (the copy is made: only the patch file wasn't)
                    say("Done: " + "; ".join(did) + f".\nSaved as {os.path.basename(dest)}. The patch file wasn't made: "
                        f"{why}", "#a60")
                elif why:
                    say(f"Nothing was changed: {why}", "#a33")
                state["busy"] = False
                frm.after(0, refresh)
        threading.Thread(target=work, daemon=True).start()

    def apply_file():
        if state["busy"]:
            return
        pf = filedialog.askopenfilename(title="A patch file", filetypes=[("Patch files", "*.xdelta *.vcdiff"),
                                                                         ("All files", "*.*")])
        if not pf:
            return
        try:
            info = CP.patch_info(pf)
        except CP.PatchError as e:
            return say(f"Can't use that patch: {e}", "#a33")
        did = (info.get("mvp05plus") or {}).get("done") or []
        src = filedialog.askopenfilename(title="Your original disc image (unchanged)", filetypes=[
            ("Disc images", "*.iso *.gcm *.xiso"), ("All files", "*.*")])
        if not src:
            return
        stem, ext = os.path.splitext(os.path.basename(src))
        dest = filedialog.asksaveasfilename(title="Save the patched copy as", initialdir=os.path.dirname(src),
                                            initialfile=info.get("name") or f"{stem} (patched){ext}",
                                            defaultextension=ext)
        if not dest:
            return
        state["busy"] = True
        go_b.configure(state="disabled")

        def work():
            try:
                CP.apply_patch(src, pf, dest, lambda a, b: say(f"Applying... {a * 100 // max(b, 1)}%"))
                say(f"Done: {os.path.basename(dest)}" + (" (" + "; ".join(did) + ")" if did else "") + ".", "#2a6")
            except (CP.PatchError, OSError) as e:
                say(f"Nothing was made: {e}", "#a33")
            except Exception as e:
                say(f"Nothing was made: something went wrong ({type(e).__name__}: {e})", "#a33")
            finally:
                state["busy"] = False
                frm.after(0, refresh)
        threading.Thread(target=work, daemon=True).start()

    def restore():
        if state["busy"]:
            return
        try:
            back = CP.restore_folder(state["path"])
            say("Put back: " + ", ".join(back) + "." if back else "Nothing to put back: the folder is the game's.")
        except (D.DiscError, OSError) as e:
            say(f"Couldn't: {e}", "#a33")

    return refresh


def team_changer_tool(frm, root, tk, ttk, shared=None):
    """Team Changer (tywiggins'): the organization the dynasty's player controls, changed in the running game or in
    a dynasty or owner mode save; the Save Editor's Team Changer tab. shared: the Save Editor's chosen save or None."""
    import saves05 as S
    import team_changer as TC

    ttk.Label(frm, foreground="#666", wraplength=540, justify="left", text=(
        "Change to another organization in a dynasty or owner mode. In the running game, save afterwards to "
        "keep it. Also in the game's Tools menu (F10).")).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 8))
    how = tk.StringVar(value="game")
    ttk.Radiobutton(frm, variable=how, value="game", text="In the running game").grid(row=2, column=0, columnspan=3,
                                                                                       sticky="w")
    ttk.Radiobutton(frm, variable=how, value="save", text=(
        "In the save picked above, with the game closed" if shared is not None else
        "In a saved dynasty, with the game closed:")).grid(row=3, column=0, columnspan=2, sticky="w")
    save_box = ttk.Combobox(frm, state="readonly", width=34)
    if shared is None:
        save_box.grid(row=3, column=2, sticky="w", padx=(6, 0))
    else:
        how.set("save")
    find_b = ttk.Button(frm, text="Find the save")
    find_b.grid(row=4, column=0, sticky="w", pady=(8, 0))
    now = ttk.Label(frm, text="")
    now.grid(row=4, column=1, columnspan=2, sticky="w", padx=10, pady=(8, 0))
    box = ttk.Combobox(frm, state="disabled", width=24, values=list(TC.ORGS))
    box.grid(row=5, column=0, sticky="w", pady=(10, 0))
    take = ttk.Button(frm, text="Change Team", state="disabled")
    take.grid(row=5, column=1, sticky="w", padx=10, pady=(10, 0))
    note = ttk.Label(frm, wraplength=540, justify="left")
    note.grid(row=6, column=0, columnspan=3, sticky="w", pady=(10, 0))
    ttk.Label(frm, foreground="#888", text="Based on tywiggins' MVP 2005 Team Changer.").grid(
        row=7, column=0, columnspan=3, sticky="w", pady=(16, 0))
    found, saves = {}, []

    def say(text, colour="#555"):
        note.configure(text=text, foreground=colour)

    def load_saves(*_):
        if shared is not None:
            return reset()
        saves[:] = [x for x in S.list_saves(root) if x["type"] in ("Dynasty", "Owner Mode")]
        save_box.configure(values=[f"{x['name']} ({when_text(x['when'])})" for x in saves])
        if saves and save_box.current() < 0:
            save_box.current(0)
        if not saves:
            save_box.set("(no dynasty saves yet)")

    def reset(*_):
        found.clear()
        now.configure(text="")
        take.configure(state="disabled")
        box.configure(state="disabled")
        say("")

    def look():
        reset()
        if how.get() == "save":
            pick_ = shared() if shared is not None else (saves[save_box.current()] if saves and
                                                         save_box.current() >= 0 else None)
            if pick_ is None:
                return say("Pick a dynasty or owner mode save first.", "#a33")
            folder = pick_["folder"]
            try:
                got = TC.read_save(folder)
            except (TC.TeamError, S.SaveError, OSError) as e:
                return say(f"{e}.", "#a33")
            found.update(where="save", folder=folder, org=got["org"])
        else:
            try:
                h, addr, org = TC.find()
            except TC.TeamError as e:
                return say(f"{e}.", "#a33")
            import ctypes
            ctypes.windll.kernel32.CloseHandle(h)
            found.update(where="game", addr=addr, org=org)
        now.configure(text=f"You control: the {TC.ORGS[found['org']]}")
        box.configure(state="readonly")
        box.current(found["org"])
        pick()

    def pick(*_):
        take.configure(state="normal" if found and box.current() >= 0 and box.current() != found["org"] else "disabled")

    def go():
        org = box.current()
        if found.get("where") == "save":
            try:
                TC.change_save(root, found["folder"], org, say=lambda t: None)
            except (TC.TeamError, S.SaveError, OSError) as e:
                return say(f"Not changed: {e}.", "#a33")
            done = f"Done: the save controls the {TC.ORGS[org]} (the save was backed up first)."
        else:
            try:
                h, addr, cur = TC.find()
                TC.change(h, addr, org)
            except TC.TeamError as e:
                return say(f"Not changed: {e}.", "#a33")
            found.update(addr=addr)
            done = f"Done: you control the {TC.ORGS[org]}. Save the dynasty in the game to keep it."
        found.update(org=org)
        now.configure(text=f"You control: the {TC.ORGS[org]}")
        pick()
        say(done, "#1a7f37")

    find_b.configure(command=look)
    take.configure(command=go)
    box.bind("<<ComboboxSelected>>", pick)
    how.trace_add("write", reset)
    save_box.bind("<<ComboboxSelected>>", reset)
    load_saves()
    return load_saves  # (the saves listed again each time the page is opened)


def playoffs_tool(frm, root, tk, ttk, shared=None):
    """Playoffs Editor (from tywiggins' Playoffs Creator): the teams of a playoff round, swapped before its first game, in the running game
    or a dynasty save; the Save Editor's Playoffs Editor tab. shared: its chosen save ({folder, type, name}) or None."""
    import playoffs05 as PO
    import saves05 as S
    from tkinter import messagebox

    if shared is None:
        ttk.Label(frm, text="Playoffs Editor", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=4,
                                                                                    sticky="w")
    ttk.Label(frm, foreground="#666", wraplength=560, justify="left", text=(
        "Swap teams in a playoff round before its first game. Each series keeps its dates and home field. Also in the "
        "game: F10.")).grid(
        row=1, column=0, columnspan=4, sticky="w", pady=(0, 8))
    how = tk.StringVar(value="game" if shared is None else "save")
    ttk.Radiobutton(frm, variable=how, value="game", text="In the running game (save the dynasty there afterwards)").grid(
        row=2 if shared is None else 3, column=0, columnspan=4, sticky="w")
    ttk.Radiobutton(frm, variable=how, value="save", text="In a saved dynasty, with the game closed:" if shared is None
                    else "In the save picked above, with the game closed").grid(
        row=3 if shared is None else 2, column=0, columnspan=2 if shared is None else 4, sticky="w")
    save_box = ttk.Combobox(frm, state="readonly", width=34)
    if shared is None:
        save_box.grid(row=3, column=2, columnspan=2, sticky="w", padx=(6, 0))
    find_b = ttk.Button(frm, text="Find the playoffs")
    find_b.grid(row=4, column=0, sticky="w", pady=(8, 4))
    grid = ttk.Frame(frm)
    grid.grid(row=5, column=0, columnspan=4, sticky="w")
    note = ttk.Label(frm, wraplength=560, justify="left")
    note.grid(row=6, column=0, columnspan=4, sticky="w", pady=4)
    change_b = ttk.Button(frm, text="Change the teams", state="disabled")
    change_b.grid(row=7, column=0, sticky="w")
    ttk.Label(frm, foreground="#888", text="Based on tywiggins' MVP 2005 Playoffs Creator.").grid(
        row=8, column=0, columnspan=4, sticky="w", pady=(16, 0))
    state, saves, boxes = {}, [], []

    def say(text, colour="#555"):
        note.configure(text=text, foreground=colour)

    def load_saves(*_):
        if shared is not None:
            return
        saves[:] = [x for x in S.list_saves(root) if x["type"] in ("Dynasty", "Owner Mode")]
        save_box.configure(values=[f"{x['name']} ({when_text(x['when'])})" for x in saves])
        if saves and save_box.current() < 0:
            save_box.current(0)
        if not saves:
            save_box.set("(no dynasty saves yet)")

    def show(ss):
        for w in grid.winfo_children():
            w.destroy()
        boxes.clear()
        for i, srs in enumerate(ss):
            ttk.Label(grid, text=f"Series {i + 1}:").grid(row=i, column=0, sticky="w", pady=2)
            for j, t in enumerate((srs["home"], srs["away"])):
                b = ttk.Combobox(grid, state="readonly", width=16, values=list(PO.ORGS))
                b.current(PO.IDS.index(t))
                b.grid(row=i, column=1 + 2 * j, padx=(8, 0), pady=2)
                b.bind("<<ComboboxSelected>>", ready)
                boxes.append((t, b))
            ttk.Label(grid, text="(home first)" if i == 0 else "", foreground="#888").grid(row=i, column=4, padx=8)
            ttk.Label(grid, text="vs").grid(row=i, column=2, padx=(8, 0))

    def changes():
        return {t: PO.IDS[b.current()] for t, b in boxes if PO.IDS[b.current()] != t}

    def ready(*_):
        change_b.configure(state="normal" if state and changes() else "disabled")

    def find():
        state.clear()
        show([])
        ready()
        try:
            if how.get() == "save":
                x = shared() if shared is not None else saves[save_box.current()] if saves and save_box.current() >= 0 \
                    else None
                if x is None:
                    return say("No dynasty save to choose: save one in the game first.", "#a33")
                with open(os.path.join(x["folder"], "data.dat"), "rb") as f:
                    ss = PO.read_save(f.read())
                state.update(kind="save", save=x)
            else:
                h, addr, ss = PO.find()
                import ctypes
                ctypes.windll.kernel32.CloseHandle(h)
                state.update(kind="game")
        except (OSError, PO.PlayoffsError) as e:
            return say(f"{e}.", "#a33")
        show(ss)
        say(f"This round: {len(ss)} series, {sum(x['games'] for x in ss)} games. Pick new teams, then change them.")

    def go():
        ch = changes()
        try:
            if state.get("kind") == "save":
                x = state["save"]
                if S.game_running():
                    raise PO.PlayoffsError("close MVP05.exe first: the game keeps its saves open while it runs")
                dat = os.path.join(x["folder"], "data.dat")
                with open(dat, "rb") as f:
                    out = PO.write_save(f.read(), ch)
                S.backup_folder(root, x["folder"], "changing the playoff teams")
                with open(dat + ".new", "wb") as f:
                    f.write(out)
                os.replace(dat + ".new", dat)
                load_saves()
                done = f"Done: load \"{x['name']}\" in the game. The old save is in Saves > Backups."
            else:
                h, addr, _ = PO.find()
                PO.change(h, addr, ch)
                done = "Done. Save the dynasty in the game to keep it."
        except (OSError, PO.PlayoffsError) as e:
            return say(f"Not changed: {e}.", "#a33")
        names = ", ".join(f"the {PO.name(new)} in place of the {PO.name(old)}" for old, new in ch.items())
        say(f"The playoffs have {names}. {done}", "#1a7f37")
        state.clear()
        ready()

    find_b.configure(command=find)
    change_b.configure(command=go)
    clear = lambda *_: (state.clear(), show([]), ready(), say(""))
    how.trace_add("write", clear)
    return load_saves if shared is None else clear


def payroll_tool(frm, root, tk, ttk, shared=None):
    """Payroll budget: the budget of a dynasty's or owner mode's own team, and an owner mode's bank balance, changed
    in its save (budget05.py); the Save Editor's Budget tab. shared: the Save Editor's chosen save ({folder, type})
    or None. The game's Tools menu (F10, Dynasty) does the same in the one that's loaded."""
    import budget05 as BU
    import saves05 as S

    frm.columnconfigure(1, weight=1)
    ttk.Label(frm, foreground="#666", wraplength=540, justify="left", text=(
        "Your organization's salary budget (majors and minors) and, in owner mode, the bank balance. Also in the "
        "game: F10 (Dynasty).")).grid(
        row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))
    box = ttk.Combobox(frm, state="readonly", width=40)
    if shared is None:
        ttk.Label(frm, text="Save").grid(row=2, column=0, sticky="w")
        box.grid(row=2, column=1, sticky="w", padx=(10, 0), pady=2)
    ttk.Label(frm, text="Team").grid(row=3, column=0, sticky="w")
    team = ttk.Label(frm, text="")
    team.grid(row=3, column=1, sticky="w", padx=(10, 0), pady=2)
    ttk.Label(frm, text="Budget now").grid(row=4, column=0, sticky="w")
    now = ttk.Label(frm, text="")
    now.grid(row=4, column=1, sticky="w", padx=(10, 0), pady=2)
    ttk.Label(frm, text="New budget").grid(row=5, column=0, sticky="w")
    line = ttk.Frame(frm)
    line.grid(row=5, column=1, sticky="w", padx=(10, 0), pady=2)
    ttk.Label(line, text="$").pack(side="left")
    want = tk.StringVar()
    ttk.Spinbox(line, textvariable=want, from_=0.1, to=3000, increment=5, width=10).pack(side="left")
    ttk.Label(line, text="million (in steps of $0.1 million)", foreground="#666").pack(side="left", padx=6)
    ttk.Label(frm, text="Bank balance").grid(row=6, column=0, sticky="w")
    bank_line = ttk.Frame(frm)
    bank_line.grid(row=6, column=1, sticky="w", padx=(10, 0), pady=2)
    ttk.Label(bank_line, text="$").pack(side="left")
    bank = tk.StringVar()
    bank_box = ttk.Spinbox(bank_line, textvariable=bank, from_=-1000, to=10000, increment=1, width=10)
    bank_box.pack(side="left")
    bank_note = ttk.Label(bank_line, text="million (owner mode only)", foreground="#666")
    bank_note.pack(side="left", padx=6)
    bar = ttk.Frame(frm)
    bar.grid(row=7, column=0, columnspan=3, sticky="we", pady=(12, 0))
    save_b = ttk.Button(bar, text="Save budget", state="disabled")
    save_b.pack(side="left")
    note = ttk.Label(frm, text="", wraplength=560, justify="left")
    note.grid(row=8, column=0, columnspan=3, sticky="w", pady=(6, 0))
    saves = []

    def say(text, colour="#555"):
        note.configure(text=text, foreground=colour)

    def chosen():
        if shared is not None:
            return shared()
        return saves[box.current()] if saves and box.current() >= 0 else None

    def show(*_):
        team.configure(text="")
        now.configure(text="")
        save_b.configure(state="disabled")
        if chosen() is None:
            return
        try:
            r = BU.read(chosen()["folder"])
        except Exception as e:
            return say(f"Can't read that save: {e}", "#a33")
        team.configure(text=r["team"])
        now.configure(text=f"${r['budget'] / 1e6:.1f} million")
        want.set(f"{r['budget'] / 1e6:.1f}")
        owner = r["bank"] is not None
        bank.set(f"{r['bank'] / 1e6:.2f}" if owner else "")
        bank_box.configure(state="normal" if owner else "disabled")
        bank_note.configure(text="million" if owner else "million (owner mode only)")
        save_b.configure(state="normal")

    def load_saves():
        if shared is not None:
            return show()
        old = box.get()
        saves[:] = [s for s in S.list_saves(root) if s["type"] in ("Dynasty", "Owner Mode")]
        labels = [f"{s['name']} ({when_text(s['when'])})" for s in saves]
        box.configure(values=labels)
        if old in labels:
            box.set(old)
        elif labels:
            box.current(0)
        else:
            box.set("(no dynasty or owner mode saves yet: start one and save it)")
        show()

    def save():
        try:
            dollars = float(want.get().replace("$", "").replace(",", "")) * 1e6
            assert 100000 <= dollars <= 3.3e9
        except (ValueError, AssertionError):
            return say("Enter the new budget in millions of dollars, like 120 or 87.5.", "#a33")
        s = chosen()
        money = None
        if s["type"] == "Owner Mode":
            try:
                money = float(bank.get().replace("$", "").replace(",", "")) * 1e6
                assert -1e9 <= money <= 1e10
            except (ValueError, AssertionError):
                return say("Enter the bank balance in millions of dollars, like 2 or 15.5.", "#a33")
        try:
            got = BU.write(root, s["folder"], dollars, say=lambda t: None, bank=money)
        except Exception as e:
            return say(f"Nothing was changed: {e}.", "#a33")
        load_saves()
        say(f"Saved: a ${got / 1e6:.1f} million budget" + (f" and ${money / 1e6:.2f} million in the bank"
                                                           if money is not None else "") +
            ". The old save is in Saves > Backups.", "#1a7f37")

    box.bind("<<ComboboxSelected>>", lambda _: (say(""), show()))
    save_b.configure(command=save)
    return lambda: (say(""), load_saves())


def save_editor_tool(frm, root, tk, ttk):
    """Dynasty/Roster/Owner Save Editor (editor05.py): in a dynasty or roster save, with the game closed, a pitcher's
    pitching, a player's ratings, positions, player info and name changed, trades made and free agents signed; in a
    dynasty also contracts and injuries changed, or a retired player brought back as a free agent from an earlier copy
    of the save; and in a dynasty or owner mode save the payroll budget (payroll_tool) and the team you control
    (team_changer_tool). Each change backs the save up first."""
    import editor05 as E
    import saves05 as S
    import windups06
    from tkinter import filedialog

    E.mod06 = lambda field: windups06.installed(root, field)  # (its deliveries and stances are listed with the mod on)
    def names_of(box, n):  # (looked up as the list opens: the mod may have been turned on since)
        box.configure(postcommand=lambda: box.configure(values=E.named_list(n)))
        return box

    frm.columnconfigure(1, weight=1)
    ttk.Label(frm, text="Dynasty/Roster/Owner Save Editor", font=("Segoe UI", 10, "bold")).grid(
        row=0, column=0, columnspan=3, sticky="w")
    ttk.Label(frm, foreground="#666", wraplength=560, justify="left", text=(
        "Edit a dynasty, owner mode or roster save with the game closed. Each change backs up the save first "
        "(Saves > Backups).")).grid(
        row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))
    ttk.Label(frm, text="Save").grid(row=2, column=0, sticky="w")
    box = ttk.Combobox(frm, state="readonly", width=40)
    box.grid(row=2, column=1, sticky="w", padx=(10, 0), pady=2)
    note = ttk.Label(frm, text="", wraplength=560, justify="left")
    note.grid(row=4, column=0, columnspan=3, sticky="w", pady=(6, 0))
    book = ttk.Notebook(frm)
    book.grid(row=3, column=0, columnspan=3, sticky="nwe", pady=(10, 0))
    book.after_idle(lambda: fit_to_tab(book))
    saves, st = [], {}

    def say(text, colour="#555"):
        note.configure(text=text, foreground=colour)

    def editor():
        """the chosen save: read once and kept while its file is unchanged and nothing has changed it in memory
        (each tab's opening is quick then); read fresh otherwise"""
        if box.current() < 0 or not saves:
            raise E.EditError("pick a save first")
        folder = saves[box.current()]["folder"]
        try:
            stat_ = os.stat(os.path.join(folder, "data.dat"))
            sig = (folder, stat_.st_mtime_ns, stat_.st_size)
        except OSError:
            sig = None
        c = st.get("ed")
        if sig and c and c[0] == sig and not c[1].changed and c[1].x == c[2] and c[1].save.get("placed") == c[3]:
            return c[1]
        e = E.open_save(folder)
        if sig:
            st["ed"] = (sig, e, bytes(e.x), dict(e.save.get("placed") or {}))
        return e

    def finder(parent, label, keep, height=5):
        """a name box, Find and, beside them, a list of the players found (keep(editor, key): the ones this tab is
        for); returns (the list, the found [(key, name)], a function giving the chosen key or None)"""
        area = ttk.Frame(parent)
        area.grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(area, text=label).grid(row=0, column=0, sticky="nw", pady=(3, 0))
        line = ttk.Frame(area)
        line.grid(row=0, column=1, sticky="nw", padx=(10, 0))
        under = ttk.Frame(area)
        under.grid(row=1, column=1, sticky="nw", padx=(10, 0), pady=(6, 0))
        q = tk.StringVar()
        ent = ttk.Entry(line, textvariable=q, width=24)
        ent.pack(side="left")
        go = ttk.Button(line, text="Find")
        go.pack(side="left", padx=6)
        lst = tk.Listbox(area, height=height, width=40, exportselection=False)
        lst.grid(row=0, column=2, rowspan=2, sticky="nw", padx=(10, 0))
        more = ttk.Scrollbar(area, orient="vertical", command=lst.yview)
        more.grid(row=0, column=3, rowspan=2, sticky="ns")
        lst.configure(yscrollcommand=more.set)
        found = []

        def run(*_):
            lst.delete(0, "end")
            found[:] = []
            lst.event_generate("<<Cleared>>")
            try:
                e = editor()
            except Exception as ex:
                return say(f"Can't read that save: {ex}", "#a33")
            found[:] = [(k, n) for k, n in e.find(q.get()) if keep(e, k)][:200] if q.get().strip() else []
            for k, n in found:
                lst.insert("end", n)
            say("" if found or not q.get().strip() else f"No {label.lower()} by that name in this save.")

        go.configure(command=run)
        ent.bind("<Return>", run)
        lst.under, lst.query = under, q  # (for a button under the name, and to look a player up from code)
        chosen = lambda: found[lst.curselection()[0]][0] if lst.curselection() else None
        return lst, found, chosen, run

    def number(var, what, top=100):
        try:
            v = int(float(var.get()))
        except ValueError:
            raise E.EditError(f"{what}: give it as a number")
        return max(0, min(top, v))

    # ---- players: one Find for his Ratings, Pitching, Contract, Player Info and Details, each a tab under it ----
    plf = ttk.Frame(book, padding=10)
    book.add(plf, text="Players")
    plf.columnconfigure(1, weight=1)
    slist, sfound, schosen, srun = finder(plf, "Player", lambda e, k: True)
    screate = ttk.Button(slist.under, text="Create player...")
    screate.pack(side="left")

    def create_player():
        """a new free agent: name, position, bats and throws, age, number and a starting level for every rating"""
        try:
            e = editor()
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        if e.rosters:
            return say("Roster saves have no spare players to make over: create players in a dynasty or owner save.",
                       "#a33")
        w = tk.Toplevel(plf.winfo_toplevel())
        w.title("Create Player")
        w.transient(plf.winfo_toplevel())
        f = ttk.Frame(w, padding=12)
        f.pack(fill="both", expand=True)
        v = dict(first=tk.StringVar(), last=tk.StringVar(), pos=tk.StringVar(value="SS"), bats=tk.StringVar(value="R"),
                 throws=tk.StringVar(value="R"), age=tk.StringVar(value="24"), number=tk.StringVar(value="0"),
                 level=tk.StringVar(value="Average"))
        rows_ = (("First name", ttk.Entry(f, textvariable=v["first"], width=16)),
                 ("Last name", ttk.Entry(f, textvariable=v["last"], width=20)),
                 ("Position", ttk.Combobox(f, textvariable=v["pos"], state="readonly", width=6,
                                           values=[E.PRIMARY[c] for c in (0, 10, 1, 2, 3, 4, 5, 6, 7, 8)])),
                 ("Bats", ttk.Combobox(f, textvariable=v["bats"], values=list(E.BATS), state="readonly", width=4)),
                 ("Throws", ttk.Combobox(f, textvariable=v["throws"], values=list(E.THROWS), state="readonly",
                                         width=4)),
                 ("Age", ttk.Spinbox(f, textvariable=v["age"], from_=17, to=45, width=5)),
                 ("Number", ttk.Spinbox(f, textvariable=v["number"], from_=0, to=99, width=5)),
                 ("Ratings", ttk.Combobox(f, textvariable=v["level"], values=list(E.Editor.LEVELS), state="readonly",
                                          width=10)))
        for i, (t_, wdg) in enumerate(rows_):
            ttk.Label(f, text=t_).grid(row=i, column=0, sticky="w", pady=2)
            wdg.grid(row=i, column=1, sticky="w", padx=(10, 0), pady=2)
        ttk.Label(f, foreground="#666", wraplength=300, justify="left", text=(
            "He joins the free agents (sign him in Transactions). Every rating starts at the level picked "
            f"({', '.join(f'{n} {r}' for n, r in E.Editor.LEVELS.items())}); fine-tune them here after.")).grid(
            row=len(rows_), column=0, columnspan=2, sticky="w", pady=(8, 0))
        msg = ttk.Label(f, text="", foreground="#a33", wraplength=300, justify="left")
        msg.grid(row=len(rows_) + 1, column=0, columnspan=2, sticky="w")

        def go():
            try:
                import datetime as dt_
                try:
                    age, num = int(float(v["age"].get())), int(float(v["number"].get()))
                except (ValueError, OverflowError):
                    raise E.EditError("give the age and the number as numbers") from None
                if not 16 <= age <= 60:
                    raise E.EditError("the age is 16 to 60")
                e2 = editor()
                born = dt_.date(e2._year() - age, 4, 1)
                code = next(c for c, n in E.PRIMARY.items() if n == v["pos"].get())
                k = e2.create_player(v["first"].get(), v["last"].get(), code, E.BATS.index(v["bats"].get()),
                                     E.THROWS.index(v["throws"].get()), born, v["level"].get(),
                                     num, db=database())
                e2.write(root, "Save Editor - create player")
            except Exception as ex:
                return msg.configure(text=f"Nothing was changed: {ex}.")
            name = e2.name(k)
            w.destroy()
            load_saves()
            slist.query.set(name)
            srun()
            if sfound:
                slist.selection_set(0)
                slist.event_generate("<<ListboxSelect>>")
                sshow()
            say(f"Created {name}, a free agent. The old save is in Saves > Backups.", "#1a7f37")
        bar = ttk.Frame(f)
        bar.grid(row=len(rows_) + 2, column=0, columnspan=2, sticky="we", pady=(10, 0))
        ttk.Button(bar, text="Cancel", command=w.destroy).pack(side="right")
        ttk.Button(bar, text="Create", command=go).pack(side="right", padx=(0, 6))
        w.bind("<Escape>", lambda _: w.destroy())
        rows_[0][1].focus_set()
        w.grab_set()

    screate.configure(command=create_player)
    pbook = ttk.Notebook(plf)
    pbook.grid(row=2, column=0, columnspan=2, sticky="nwe", pady=(6, 0))
    # (Ratings, Pitching, Contract and Player Info share one height, the tallest's, so switching among them doesn't resize the
    # window; only Details, much taller, makes it grow while it's open)
    pbook.after_idle(lambda: fit_to_tab(pbook, min_tab=("Ratings", "Pitching", "Contract", "Player Info")))
    shows = {}  # (each tab's show; a tab is read when it's opened, once a player, so edits on another tab stay)

    def sshow(*_):
        k = schosen()
        if k is None:
            return
        try:
            pit = bool(editor().pitches(k))
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        pbook.tab(pf, state="normal" if pit else "hidden")  # (no Pitching tab for a hitter)
        if not pit and pbook.select() == str(pf):
            pbook.select(af)
        st["shown"] = set()
        # (every tab filled in now, not when it's first opened: a switch then only shows what's there, with nothing
        # drawn in pieces; edits on one tab still stay when another is opened, as none is read again)
        for t_, show_ in shows.items():
            if t_ == str(pf) and not pit:
                continue
            st["shown"].add(t_)
            try:
                show_()
            except Exception:
                pass

    def sub(*_):
        cur = pbook.select()
        if schosen() is None or cur in st.setdefault("shown", set()) or cur not in shows:
            return
        st["shown"].add(cur)
        shows[cur]()

    def scleared(*_):
        pbook.tab(pf, state="normal")
        st["shown"] = set()
        for b_ in (psave, asave, csave, cpers, nsave, dsave, days_box, heal_b):
            b_.configure(state="disabled")

    slist.bind("<<ListboxSelect>>", sshow)
    slist.bind("<<Cleared>>", scleared)
    pbook.bind("<<NotebookTabChanged>>", sub, add="+")

    # ---- pitching --------------------------------------------------------------------------------------------
    pf = ttk.Frame(pbook, padding=8)
    pbook.add(pf, text="Pitching")
    pf.columnconfigure(1, weight=1)
    plist, pfound, pchosen = slist, sfound, schosen
    top = ttk.Frame(pf)
    top.grid(row=2, column=0, columnspan=2, sticky="w")
    sv_, fc_, fv_ = tk.StringVar(), tk.StringVar(), tk.StringVar()
    for c, (t, v) in enumerate((("Stamina", sv_), ("Fastball control", fc_), ("Fastball velocity", fv_))):
        ttk.Label(top, text=t).grid(row=0, column=2 * c, sticky="w", padx=(4 if c == 0 else 14, 4))
        ttk.Spinbox(top, textvariable=v, from_=0, to=E.TOP_FASTBALL if v is fv_ else 100, increment=1, width=6).grid(
            row=0, column=2 * c + 1)
    role = tk.StringVar()  # (his position: SP or RP, the Edit Player screen's)
    ttk.Label(top, text="Position").grid(row=0, column=6, sticky="w", padx=(14, 4))
    ttk.Combobox(top, textvariable=role, values=[E.PRIMARY[c] for c in E.PITCHER], state="readonly",
                 width=5).grid(row=0, column=7)
    pdet = {}  # (his pickoff move and delivery, kept with the rest of a player: E.DETAILS)
    for c, n in enumerate(("pickoff", "delivery")):
        pdet[n] = tk.StringVar()
        ttk.Label(top, text=E.DETAIL[n][1]).grid(row=1, column=2 * c, sticky="w", padx=(4 if c == 0 else 14, 4),
                                                 pady=(4, 0))
        (names_of(ttk.Combobox(top, textvariable=pdet[n], values=E.named_list(n), state="readonly", width=16), n)
         if n in E.NAMED else
         ttk.Spinbox(top, textvariable=pdet[n], from_=0, to=100, width=6)).grid(row=1, column=2 * c + 1, pady=(4, 0),
                                                                                columnspan=2 if n in E.NAMED else 1)
    grid = ttk.Frame(pf)
    grid.grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))
    for c, t in enumerate(("", "Pitch", "Movement", "Breaks", "Control", "Velocity")):
        ttk.Label(grid, text=t, foreground="#666").grid(row=0, column=c, sticky="w", padx=4)
    kinds = ["(none)"] + [E.PITCHES[k] for k in sorted(E.PITCHES)]
    rows = []
    for i in range(4):
        ttk.Label(grid, text=f"Pitch {i + 2}").grid(row=i + 1, column=0, sticky="w", padx=4)
        kv, mv, bv, cv, vv = (tk.StringVar() for _ in range(5))
        kbox = ttk.Combobox(grid, textvariable=kv, values=kinds, state="readonly", width=18)
        kbox.grid(row=i + 1, column=1, padx=4, pady=1)
        kbox.bind("<<ComboboxSelected>>", lambda _, i=i: pkind(i), add="+")
        ttk.Spinbox(grid, textvariable=mv, from_=0, to=100, increment=5, width=6).grid(row=i + 1, column=2, padx=4)
        bbox = ttk.Combobox(grid, textvariable=bv, values=[n for w_, n in E.BREAK_NAMES.items() if w_],
                            state="readonly", width=16)
        bbox.grid(row=i + 1, column=3, padx=4)
        ttk.Spinbox(grid, textvariable=cv, from_=0, to=100, increment=1, width=6).grid(row=i + 1, column=4, padx=4)
        ttk.Spinbox(grid, textvariable=vv, from_=0, to=100, increment=1, width=6).grid(row=i + 1, column=5, padx=4)
        rows.append((kv, mv, bv, cv, vv))

    def pkind(i):
        """another pitch picked: it breaks the way that type usually does, until another way is picked"""
        kind = next((n for n, t in E.PITCHES.items() if t == rows[i][0].get()), 0)
        try:
            rows[i][2].set(editor().usual_break(st["pk"], kind) if kind else "")
        except Exception:  # (no player picked yet)
            rows[i][2].set("")
    pbar = ttk.Frame(pf)
    pbar.grid(row=4, column=0, columnspan=2, sticky="we", pady=(8, 0))
    psave = ttk.Button(pbar, text="Save pitching", state="disabled")
    psave.pack(side="left")

    def pshow(*_):
        k = pchosen()
        if k is None:
            return
        try:
            p = editor().pitches(k)
            det = editor().details(k)
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        st["pk"] = k
        for n, v in pdet.items():
            v.set(E.named(n, det[n]) if n in E.NAMED and n in det else det.get(n, ""))
        st["prole"] = editor().positions(k)[0]
        role.set(E.PRIMARY.get(st["prole"], ""))
        sv_.set(p["stamina"]), fc_.set(p["fastball"]["control"]), fv_.set(p["fastball"]["velocity"])
        for (kv, mv, bv, cv, vv), q in zip(rows, p["pitches"]):
            if q:
                kv.set(q["name"]), mv.set(E.movement_shown(q["movement"])), cv.set(q["control"]), vv.set(q["velocity"])
                bv.set(editor().break_name(k, q["way"]))
            else:
                kv.set("(none)"), mv.set(""), bv.set(""), cv.set(""), vv.set("")
        psave.configure(state="normal")

    def psave_go():
        try:
            e = editor()
            k = st["pk"]
            e.set_pitching(k, number(sv_, "Stamina"), number(fc_, "Fastball control"),
                           number(fv_, "Fastball velocity", E.TOP_FASTBALL))
            for i, (kv, mv, bv, cv, vv) in enumerate(rows):
                name = kv.get()
                kind = next((n for n, t in E.PITCHES.items() if t == name), 0)
                if kind:
                    try:
                        m, c, v = (int(float(z.get())) for z in (mv, cv, vv))
                    except ValueError:
                        return say(f"Pitch {i + 2}: give its movement, control and velocity as numbers.", "#a33")
                    e.set_pitch(k, i, kind, E.movement_kept(m), max(0, min(100, c)), max(0, min(100, v)),
                                e.break_way(k, bv.get()) if bv.get() else None)
                else:
                    e.set_pitch(k, i, 0, 0, 0, 0)
            r_ = next((c for c in E.PITCHER if E.PRIMARY[c] == role.get()), st.get("prole"))
            if r_ != st.get("prole"):
                e.set_positions(k, r_)
            e.set_details(k, **{n: E.named_value(n, v.get()) if n in E.NAMED else number(v, E.DETAIL[n][1])
                                 for n, v in pdet.items()})
            e.write(root, "Save Editor - pitching")
        except Exception as ex:
            return say(f"Nothing was changed: {ex}.", "#a33")
        load_saves()
        pshow()
        say(f"Saved {e.name(k)}'s pitching. The old save is in Saves > Backups.", "#1a7f37")

    shows[str(pf)] = pshow
    psave.configure(command=psave_go)

    # ---- ratings ---------------------------------------------------------------------------------------------
    af = ttk.Frame(pbook, padding=8)
    pbook.insert(0, af, text="Ratings")  # (first: every player has ratings)
    pbook.select(af)
    af.columnconfigure(1, weight=1)
    alist, afound, achosen = slist, sfound, schosen
    # his position and secondary one (the Edit Player screen's two slots); a pitcher's (SP or RP) is on the Pitching tab
    apos_row = ttk.Frame(af)
    apos_row.grid(row=2, column=0, columnspan=2, sticky="w", pady=(2, 0))
    apos, asec = tk.StringVar(), tk.StringVar()
    NONE = "None"
    ttk.Label(apos_row, text="Position").pack(side="left", padx=(4, 4))
    apos_box = ttk.Combobox(apos_row, textvariable=apos, state="readonly", width=6,
                            values=[E.PRIMARY[c] for c in range(1, 9)])
    apos_box.pack(side="left")
    ttk.Label(apos_row, text="Secondary").pack(side="left", padx=(24, 4))
    asec_box = ttk.Combobox(apos_row, textvariable=asec, state="readonly", width=6)
    asec_box.pack(side="left")
    adet = dict(discipline=tk.StringVar(), bunting=tk.StringVar(), starpower=tk.StringVar(), prospect=tk.BooleanVar())
    ttk.Label(apos_row, text=E.DETAIL["starpower"][1]).pack(side="left", padx=(24, 4))
    ttk.Spinbox(apos_row, textvariable=adet["starpower"], from_=0, to=7, width=4).pack(side="left")
    ttk.Checkbutton(apos_row, variable=adet["prospect"], text=E.DETAIL["prospect"][1]).pack(side="left", padx=(24, 0))

    def asec_list(*_):
        """the game's Second Position list: None, every position but his own, OF, IF, UTIL (a DH he has kept)"""
        was = st.get("apos")
        p_ = next((c for c in range(1, 9) if E.PRIMARY[c] == apos.get()), None)
        if p_ is None:
            return
        asec_box.configure(values=[NONE] + [E.SECONDARY[c] for c in E.second_choices(p_, was and was[1])])
        if asec.get() == E.PRIMARY[p_]:
            asec.set(NONE)
    apos_box.bind("<<ComboboxSelected>>", asec_list, add="+")
    agrid = ttk.Frame(af)
    agrid.grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))
    avars = {}
    hit = ("contact_l", "power_l", "contact_r", "power_r", "speed")
    field = ("fielding", "range", "arm", "accuracy", "durability", "stealing", "baserunning")
    for col, names in ((0, hit), (2, field)):
        for i, n in enumerate(names):
            avars[n] = tk.StringVar()
            ttk.Label(agrid, text=E.RATING_NAMES[n]).grid(row=i, column=col, sticky="w", padx=(4 if col == 0 else 24, 4))
            # (the fielding and running ratings go by fives above 50, by tens below: the game's steps)
            ttk.Spinbox(agrid, textvariable=avars[n], from_=0, to=100, increment=1 if n in hit else 5,
                        width=6).grid(row=i, column=col + 1, pady=1)
    for i, n in enumerate(("discipline", "bunting"), start=len(hit)):
        ttk.Label(agrid, text=E.DETAIL[n][1]).grid(row=i, column=0, sticky="w", padx=(4, 4))
        ttk.Spinbox(agrid, textvariable=adet[n], from_=0, to=100, increment=5, width=6).grid(row=i, column=1, pady=1)
    ttk.Label(af, foreground="#666", wraplength=540, justify="left", text=(
        "Fielding, running, discipline and bunting go by tens to 50, then by fives.")).grid(
        row=7, column=0, columnspan=2, sticky="w", pady=(6, 0))
    abar = ttk.Frame(af)
    abar.grid(row=8, column=0, columnspan=2, sticky="we", pady=(8, 0))
    abar2 = ttk.Frame(af)  # (Save ratings on its own line, under Export all ratings)
    abar2.grid(row=9, column=0, columnspan=2, sticky="w", pady=(8, 0))
    asave = ttk.Button(abar2, text="Save ratings", state="disabled")
    asave.pack(side="left")

    def club_name(i):
        db_ = database()
        return db_.club(db_.franchises[i]) if db_ else str(i + 1)

    def a_export():
        """every player's ratings to a CSV, to change in a spreadsheet and bring back"""
        from tkinter import filedialog
        try:
            e = editor()
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        p = filedialog.asksaveasfilename(title="Export ratings", defaultextension=".csv", initialfile="ratings.csv",
                                         filetypes=[("CSV", "*.csv")])
        if not p:
            return
        try:
            n = e.export_csv(p, club_name)
        except OSError as ex:
            return say(f"Couldn't write it: {ex}", "#a33")
        say(f"{n} players' ratings exported. Change them in a spreadsheet, then Import ratings.", "#1a7f37")

    def a_import():
        from tkinter import filedialog
        p = filedialog.askopenfilename(title="Import ratings", filetypes=[("CSV", "*.csv")])
        if not p:
            return
        try:
            e = editor()
            n, notes = e.import_csv(p)
            if n:
                e.write(root, "Save Editor - ratings from a spreadsheet")
        except Exception as ex:
            return say(f"Nothing was changed: {ex}.", "#a33")
        if n:
            load_saves()
        left = f" {len(notes)} row{'s' if len(notes) != 1 else ''} skipped: " + "; ".join(notes[:3]) + \
            ("..." if len(notes) > 3 else "") + "." if notes else ""
        say((f"Ratings changed for {n} player{'s' if n != 1 else ''}. The old save is in Saves > Backups." if n else
             "No ratings were different from the save's: nothing changed.") + left, "#1a7f37" if n else "#8a5a00")

    ttk.Button(abar, text="Export all ratings…", command=a_export).pack(side="left")
    ttk.Button(abar, text="Import ratings…", command=a_import).pack(side="left", padx=6)

    def ashow(*_):
        k = achosen()
        if k is None:
            return
        try:
            e = editor()
            r = e.ratings(k)
            pos = e.positions(k)
            det = e.details(k)
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        st["ak"], st["apos"] = k, pos
        pitcher = pos[0] in E.PITCHER
        apos.set(E.PRIMARY[pos[0]] if not pitcher else "P")
        asec.set("" if pitcher else E.SECONDARY[pos[1]] if pos[1] else NONE)
        asec_list()
        for b_ in (apos_box, asec_box):
            b_.configure(state="disabled" if pitcher else "readonly")
        for n, v in avars.items():
            v.set(r[n])
        for n, v in adet.items():
            v.set(det[n])
        asave.configure(state="normal")

    def asave_go():
        try:
            e = editor()
            k = st["ak"]
            e.set_ratings(k, **{n: number(v, E.RATING_NAMES[n]) for n, v in avars.items()})
            was = st.get("apos")
            if was and was[0] not in E.PITCHER:
                p_ = next(c for c in range(1, 9) if E.PRIMARY[c] == apos.get())
                s_ = None if asec.get() == NONE else next(c for c, n in E.SECONDARY.items() if n == asec.get())
                if (p_, s_ if s_ != p_ else None) != was:
                    e.set_positions(k, p_, s_)
            e.set_details(k, **{n: v.get() if n == "prospect" else number(v, E.DETAIL[n][1],
                                                                         7 if n == "starpower" else 100)
                                for n, v in adet.items()})
            e.write(root, "Save Editor - ratings")
        except Exception as ex:
            return say(f"Nothing was changed: {ex}.", "#a33")
        load_saves()
        ashow()
        say(f"Saved {e.name(k)}'s ratings. The old save is in Saves > Backups.", "#1a7f37")

    shows[str(af)] = ashow
    asave.configure(command=asave_go)

    # ---- player info -----------------------------------------------------------------------------------------
    # (the Edit Player screen's info: number, bats, throws, height, weight, born; and his injury, healed here)
    nf = ttk.Frame(pbook, padding=8)
    pbook.add(nf, text="Player Info")
    nf.columnconfigure(1, weight=1)
    nlist, nfound, nchosen = slist, sfound, schosen
    ngrid = ttk.Frame(nf)
    ngrid.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
    num, bats, throws, ft, inch, wt, born, first, last = (tk.StringVar() for _ in range(9))
    BATS, THROWS = {"Right": 0, "Left": 1, "Switch": 2}, {"Right": 0, "Left": 1}
    cells = (("First name", ttk.Entry(ngrid, textvariable=first, width=14)),
             ("Last name", ttk.Entry(ngrid, textvariable=last, width=18)),
             ("Number", ttk.Spinbox(ngrid, textvariable=num, from_=0, to=99, width=5)),
             ("Bats", ttk.Combobox(ngrid, textvariable=bats, values=list(BATS), state="readonly", width=7)),
             ("Throws", ttk.Combobox(ngrid, textvariable=throws, values=list(THROWS), state="readonly", width=7)),
             ("Weight (lb)", ttk.Spinbox(ngrid, textvariable=wt, from_=120, to=350, width=5)),
             ("Born (YYYY-MM-DD)", ttk.Entry(ngrid, textvariable=born, width=12)))
    for i, (t, w_) in enumerate(cells):
        ttk.Label(ngrid, text=t).grid(row=i, column=0, sticky="w", padx=(4, 8), pady=1)
        w_.grid(row=i, column=1, sticky="w", pady=1)
    ttk.Label(ngrid, text="Height").grid(row=2, column=2, sticky="w", padx=(30, 8))
    hrow = ttk.Frame(ngrid)
    hrow.grid(row=2, column=3, sticky="w")
    ttk.Spinbox(hrow, textvariable=ft, from_=5, to=7, width=3).pack(side="left")
    ttk.Label(hrow, text="ft").pack(side="left", padx=(2, 8))
    ttk.Spinbox(hrow, textvariable=inch, from_=0, to=11, width=3).pack(side="left")
    ttk.Label(hrow, text="in").pack(side="left", padx=2)
    inj_l = ttk.Label(ngrid, text="Injury")
    inj_l.grid(row=3, column=2, sticky="w", padx=(30, 8))
    hurt_lbl = ttk.Label(ngrid, text="")
    hurt_lbl.grid(row=3, column=3, sticky="w")
    days_l = ttk.Label(ngrid, text="Days left")
    days_l.grid(row=4, column=2, sticky="w", padx=(30, 8))
    days = tk.StringVar()
    drow = ttk.Frame(ngrid)
    drow.grid(row=4, column=3, sticky="w")
    injury_widgets = (inj_l, hurt_lbl, days_l, drow)  # (a dynasty's: a roster save has no injuries)
    days_box = ttk.Spinbox(drow, textvariable=days, from_=1, to=255, width=5, state="disabled")
    days_box.pack(side="left")
    heal_b = ttk.Button(drow, text="Heal", state="disabled")
    heal_b.pack(side="left", padx=(8, 0))
    nbar = ttk.Frame(nf)
    nbar.grid(row=3, column=0, columnspan=2, sticky="we", pady=(8, 0))
    nsave = ttk.Button(nbar, text="Save player info", state="disabled")
    nsave.pack(side="left")

    def hurt_text(inj):
        if not inj:
            return "Healthy"
        db_ = database()
        what = (getattr(db_, "injuries", {}) or {}).get(inj[0]) or "" if db_ else ""
        return what[:1].upper() + what[1:] if what else "Hurt"

    def nshow(*_):
        k = nchosen()
        if k is None:
            return
        try:
            e = editor()
            i, inj = e.info(k), e.injury(k)
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        st["nk"] = k
        first.set(e.first_last(k)[0])
        last.set(e.first_last(k)[1])
        for w_ in injury_widgets:
            w_.grid() if not e.rosters else w_.grid_remove()
        num.set(i["number"])
        bats.set(next(n for n, v in BATS.items() if v == i["bats"]))
        throws.set(next(n for n, v in THROWS.items() if v == i["throws"]))
        ft.set(i["height"] // 12)
        inch.set(i["height"] % 12)
        wt.set(i["weight"])
        born.set(i["born"].isoformat() if i["born"] else "")
        hurt_lbl.configure(text=hurt_text(inj))
        days.set(inj[1] if inj else "")
        days_box.configure(state="normal" if inj else "disabled")
        heal_b.configure(state="normal" if inj else "disabled",
                         text="Lift suspension" if inj and inj[0] == E.SUSPENSION else "Heal")
        nsave.configure(state="normal")

    def nsave_go():
        import datetime
        try:
            e = editor()
            k = st["nk"]
            try:
                b_ = datetime.date.fromisoformat(born.get().strip())
            except ValueError:
                return say("Nothing was changed: the birth date is year-month-day, like 1975-11-18.", "#a33")
            if (first.get().strip(), last.get().strip()) != e.first_last(k):
                e.set_name(k, first.get(), last.get())
            e.set_info(k, number(num, "Number"), BATS[bats.get()], THROWS[throws.get()],
                       12 * number(ft, "Height") + number(inch, "Height"), number(wt, "Weight", 999), b_)
            if not e.rosters and e.injury(k):
                d_ = number(days, "Days left", 255)
                if d_ < 1:
                    return say("Nothing was changed: days left is 1 or more. To heal him, use Heal.", "#a33")
                e.set_injury_days(k, d_)
            e.write(root, "Save Editor - player info")
        except Exception as ex:
            return say(f"Nothing was changed: {ex}.", "#a33")
        load_saves()
        nshow()
        say(f"Saved {e.name(k)}'s player info. The old save is in Saves > Backups.", "#1a7f37")

    def heal_go():
        try:
            e = editor()
            k = st["nk"]
            sus = (e.injury(k) or (0,))[0] == E.SUSPENSION
            e.heal(k)
            e.write(root, "Save Editor - " + ("lift suspension" if sus else "heal"))
        except Exception as ex:
            return say(f"Nothing was changed: {ex}.", "#a33")
        load_saves()
        nshow()
        say((f"{e.name(k)}'s suspension is lifted." if sus else
             f"{e.name(k)} is healed. He stays on the disabled list until he's activated in the game.") +
            " The old save is in Saves > Backups.", "#1a7f37")

    heal_b.configure(command=heal_go)
    shows[str(nf)] = nshow
    nsave.configure(command=nsave_go)

    # ---- contracts -------------------------------------------------------------------------------------------
    cf = ttk.Frame(pbook, padding=8)
    pbook.insert(str(nf), cf, text="Contract")
    cf.columnconfigure(1, weight=1)
    cchosen = schosen
    cgrid = ttk.Frame(cf)
    cgrid.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
    cpay, cyears = tk.StringVar(), tk.StringVar()
    ttk.Label(cgrid, text="Pay a year ($M)").grid(row=0, column=0, sticky="w", padx=4)
    ttk.Spinbox(cgrid, textvariable=cpay, from_=0.1, to=E.MAX_PAY / 1e6, increment=0.1, format="%.1f",
                width=8).grid(row=0, column=1, pady=1)
    ttk.Label(cgrid, text="Years left (this season counts)").grid(row=0, column=2, sticky="w", padx=(24, 4))
    ttk.Spinbox(cgrid, textvariable=cyears, from_=1, to=E.MAX_YEARS, increment=1, width=4).grid(row=0, column=3)
    # his status: the role he expects (the game's Current Contract screen), and how his playing time measures up
    clevel, crole = tk.StringVar(), tk.StringVar()
    ttk.Label(cgrid, text="Status").grid(row=1, column=0, sticky="w", padx=4, pady=(4, 0))
    cstat = ttk.Frame(cgrid)
    cstat.grid(row=1, column=1, columnspan=3, sticky="w", pady=(4, 0))
    ttk.Combobox(cstat, textvariable=clevel, values=list(E.LEVELS), state="readonly", width=5).pack(side="left")
    crole_box = ttk.Combobox(cstat, textvariable=crole, state="readonly", width=14)
    crole_box.pack(side="left", padx=(6, 0))
    cpers = ttk.Button(cstat, text="Personality...", state="disabled")
    cpers.pack(side="left", padx=(12, 0))
    chappy = tk.BooleanVar()
    chrow = ttk.Frame(cgrid)
    chrow.grid(row=2, column=0, columnspan=4, sticky="w", padx=4, pady=(4, 0))
    chappy_box = ttk.Checkbutton(chrow, variable=chappy, text="Force contract happiness")
    chappy_box.pack(side="left")
    chnow = ttk.Label(chrow, text="", foreground="#555")  # (where he stands now: the deal as he signed it)
    chnow.pack(side="left", padx=(8, 0))
    cplay = ttk.Label(cf, text="", foreground="#555", wraplength=540, justify="left")
    cplay.grid(row=7, column=0, columnspan=2, sticky="w", pady=(4, 0))
    cinfo = ttk.Label(cf, text="", foreground="#555")
    cinfo.grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))
    cmoney = ttk.Label(cf, text="", foreground="#555", wraplength=540, justify="left")
    cmoney.grid(row=6, column=0, columnspan=2, sticky="w", pady=(4, 0))

    def database():
        """the game's database (team and farm club names, for the payroll), once; None when it can't be read"""
        if "db" not in st:
            try:
                import news05 as N
                st["db"] = N.Database(root)
            except Exception:
                st["db"] = None
        return st["db"]

    def money_line(e, k, pay=None):
        """ "Royals payroll (majors and minors): $91.7M of a $91.8M budget." and what the new pay makes it"""
        db = database()
        if db is None or k is None:
            return ""
        try:
            now, new = e.payroll(db, k), e.payroll(db, k, pay) if pay is not None else None
        except Exception:
            return ""
        if not now or not now["budget"]:
            return ""
        out = f"{now['team']} payroll (majors and minors): ${now['payroll'] / 1e6:.1f}M of a ${now['budget'] / 1e6:.1f}M budget."
        if new and new["payroll"] != now["payroll"]:
            out += f" With this contract: ${new['payroll'] / 1e6:.1f}M."
            if new["payroll"] > new["budget"] and new["user"] and (e.options() or {}).get("budgets", True):
                out += (" That's over budget: the game will ask to let the CPU cut your roster (raise the budget "
                        "or trim payroll).")
        return out

    def playing_time_line(e, k):
        """ "Playing time: an Everyday player's (3.8 plate appearances a game). He's happy with his role." """
        try:
            import news05 as N_
            r = e.playing_time(k, *N_.playing_time_marks(root))
            st["cmood"] = r
        except Exception:
            r = None
        if not r:
            return "Playing time: checked for big-leaguers in a dynasty."
        if r["early"]:
            return f"Playing time: too early to judge ({r['games']} games). He's content with his role."
        p_ = r["parts"]
        import news05 as N_
        return (f"Playing time: {r['earned']} ({r['use']}). He's {r['feel']} with his role.\n"
                f"Happiness: {r['happy']}/100, {N_.PERSONALITIES[r['personality']]} (own play "
                f"{p_['individual']:.0f}/24, team {p_['team']}/25, role {p_['role']}/24, contract "
                f"{p_['contract']}/25)." + (" On the trading block: pulled 15 toward 50." if r["on_block"] else ""))

    def money_update(*_):
        if st.get("ck") is None or "ce" not in st:
            return
        try:
            pay = round(float(cpay.get()) * 10) * 100_000
        except ValueError:
            return
        line = money_line(st["ce"], st["ck"], pay)
        cmoney.configure(text=line, foreground="#a33" if "over budget" in line else "#555")

    cpay.trace_add("write", money_update)
    ttk.Label(cf, foreground="#666", wraplength=540, justify="left", text=(
        f"Pay: $0.1M to ${E.MAX_PAY / 1e6:.1f}M a year, for 1 to {E.MAX_YEARS} years. League News treats it as an "
        f"existing deal, not a signing.")).grid(
        row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))
    cbar = ttk.Frame(cf)
    cbar.grid(row=5, column=0, columnspan=2, sticky="we", pady=(8, 0))
    csave = ttk.Button(cbar, text="Save contract", state="disabled")
    csave.pack(side="left")

    def cshow(*_):
        k = cchosen()
        if k is None:
            return
        try:
            e = editor()
            on_club = k in e.save["placed"]
            c = e.contract(k) if on_club else None
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        if not on_club:
            st["ck"] = st["cstatus"] = None
            for v_ in (cpay, cyears, clevel, crole):
                v_.set("")
            chappy.set(False)
            for l_, t_ in ((cinfo, "He isn't with a club, so he has no contract. Sign him in Transactions."),
                           (chnow, ""), (cmoney, ""), (cplay, "")):
                l_.configure(text=t_)
            for w_ in (chappy_box, csave, cpers):
                w_.configure(state="disabled")
            return
        st["ck"], st["ce"] = k, e
        if c:
            cpay.set(f"{c[0] / 1e6:.1f}"), cyears.set(c[1])
            cinfo.configure(text=f"Now ${c[0] / 1e6:.1f}M a year, {c[1]} year{'s' if c[1] != 1 else ''} left.")
        else:
            cpay.set("0.3"), cyears.set(1)
            cinfo.configure(text="No contract now (a minor leaguer the game hasn't signed).")
        try:
            a_ = e.asking(k)
        except Exception:
            a_ = None
        if a_:
            lo, hi = (f"${v / 1e6:.1f}M" for v in a_["least"])
            cinfo.configure(text=cinfo.cget("text") + f"\nIn contract talks he'd ask for ${a_['ask'] / 1e6:.1f}M a "
                            f"year and take no less than {lo if lo == hi else lo + ' to ' + hi}.")
        money_update()
        try:
            df_ = e.deal_feelings(k)
            chappy.set(False)
            st["chappy"] = False
            gripe = [w_ for w_, ok_ in (("pay", df_["pay"] == 2), ("years", df_["years"] == 2),
                                        ("role", df_["role"] >= 2)) if not ok_]
            chnow.configure(text=f"now {df_['points']} of 25" + (
                f" (unhappy with his {', '.join(gripe)})" if gripe else " (got what he asked)"))
            # (forcing sets 23: pay and years as asked, the role he'd take; one already there or past it is left be)
            chappy_box.configure(state="normal" if df_["points"] < 23 else "disabled")
            stt = e.status(k)
            crole_box.configure(values=list(E.STATUS_PIT if stt["pitcher"] else E.STATUS_HIT))
            clevel.set(stt["level"]), crole.set(stt["role"])
            st["cstatus"] = (stt["level"], stt["role"])
            cplay.configure(text=playing_time_line(e, k), foreground="#555")
            cpers.configure(state="normal")
        except Exception:
            clevel.set(""), crole.set("")
            chnow.configure(text="")
            chappy_box.configure(state="disabled")
            st["cstatus"] = None
            cplay.configure(text="")
        csave.configure(state="normal")

    def csave_go():
        try:
            e = editor()
            k = st["ck"]
            try:
                pay = round(float(cpay.get()) * 10) * 100_000
                years = int(float(cyears.get()))
            except ValueError:
                raise E.EditError("give the pay and the years as numbers")
            over = "over budget" in money_line(e, k, pay)
            e.set_contract(k, pay, years)
            if st.get("cstatus") and (clevel.get(), crole.get()) != st["cstatus"]:
                e.set_status(k, clevel.get(), crole.get())
            if chappy.get() and not st.get("chappy"):
                e.set_deal_feelings(k)
            e.write(root, "Save Editor - contract")
        except Exception as ex:
            return say(f"Nothing was changed: {ex}.", "#a33")
        load_saves()
        cshow()
        say(f"Saved {e.name(k)}'s contract{' and status' if any('status' in c for c in e.changed) else ''}. "
            "The old save is in Saves > Backups." + (
            " Your team is over its budget now: the game will ask to let the CPU cut your rosters." if over else ""),
            "#b26b00" if over else "#1a7f37")

    shows[str(cf)] = cshow

    def personality_window():
        """his personality, what each weighs and what counts, in a window; picked and saved there"""
        import news05 as N_
        k = st.get("ck")
        if k is None:
            return
        try:
            e = editor()
            kind = e.personality(k)
            pit = e.status(k)["pitcher"]
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        mood = st.get("cmood") if st.get("ck") == k else None
        w = tk.Toplevel(cf.winfo_toplevel())
        w.title(f"{e.name(k)}: personality")
        w.transient(cf.winfo_toplevel())
        w.resizable(False, False)
        f = ttk.Frame(w, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, wraplength=470, justify="left", text=(
            "Happiness (out of 100) comes from four things, weighted by personality. The game never names "
            "personalities; these names are MVP05-Plus's. Pick one to change his.")).grid(row=0, column=0, columnspan=5, sticky="w", pady=(0, 8))
        heads = ("", "Own play", "Team record", "Role", "Contract")
        for c, t in enumerate(heads):
            ttk.Label(f, text=t, foreground="#666").grid(row=1, column=c, sticky="w", padx=(0, 12))
        pick = tk.IntVar(value=kind)
        for i, (nm, row) in enumerate(zip(N_.PERSONALITIES, N_.MOOD_WEIGHTS)):
            ttk.Radiobutton(f, text=nm, variable=pick, value=i).grid(row=2 + i, column=0, sticky="w", pady=1)
            for c, v in enumerate(row):
                ttk.Label(f, text=f"{round(v * 100)}%").grid(row=2 + i, column=1 + c, sticky="w")
        own = ("home runs per hit vs. power, average vs. contact, steals vs. speed." if not pit else
               "vs. last season: starters on wins, strikeouts and ERA; relievers on strikeouts and ERA; closers on "
               "saves, strikeouts and ERA. ERA is pass/fail: within 15% of last season (25% for relievers).")
        role = ("times at bat a game vs. his status." if not pit else
                "starts, save chances or innings vs. his status. Any starter in the rotation counts, whatever his "
                "spot. Losses and innings per start don't count.")
        what = (f"Own play: {own}\nRole: {role}\nTeam record: winning percentage vs. what the club was expected "
                "to do.\nContract: pay, years and role vs. what he asked for.\nA poor role score cuts own play and "
                "team record by up to half. The first 15 games ease in. The trading block pulls him 15 toward 50.")
        ttk.Label(f, text="What counts", font=("Segoe UI", 9, "bold")).grid(row=6, column=0, columnspan=5,
                                                                         sticky="w", pady=(10, 0))
        ttk.Label(f, text=what, wraplength=470, justify="left", foreground="#444").grid(
            row=7, column=0, columnspan=5, sticky="w")
        if mood:
            p_ = mood["parts"]
            ttk.Label(f, wraplength=470, justify="left", text=(
                f"Now: {mood['happy']}/100 (own play {p_['individual']:.0f}/24, team record {p_['team']}/25, "
                f"role {p_['role']}/24, contract {p_['contract']}/25).")).grid(
                row=8, column=0, columnspan=5, sticky="w", pady=(8, 0))

        def save():
            try:
                e2 = editor()
                e2.set_personality(k, pick.get())
                if not e2.changed:
                    return w.destroy()
                e2.write(root, "Save Editor - personality")
            except Exception as ex:
                w.destroy()
                return say(f"Nothing was changed: {ex}.", "#a33")
            w.destroy()
            load_saves()
            try:  # (his line again; the pay, years and status boxes keep what's in them)
                cplay.configure(text=playing_time_line(editor(), k))
            except Exception:
                pass
            say(f"Saved {e2.name(k)}'s personality: {N_.PERSONALITIES[pick.get()]}. The old save is in Saves > "
                "Backups.", "#1a7f37")
        bar = ttk.Frame(f)
        bar.grid(row=9, column=0, columnspan=5, sticky="e", pady=(12, 0))
        ttk.Button(bar, text="Close", command=w.destroy).pack(side="right")
        ttk.Button(bar, text="Save", command=save).pack(side="right", padx=(0, 6))
        w.grab_set()

    cpers.configure(command=personality_window)
    csave.configure(command=csave_go)

    # ---- player lists and the player card ---------------------------------------------------------------------
    # (the Trade and Transactions lists: Pos, Player, OVR, Age, Pay (and Level), sorted by overall as the game's
    # lists are, any column by clicking its heading; double-click or right-click a player for his card)
    PT_COLS = (("pos", "Pos", 42), ("name", "Player", 176), ("ovr", "OVR", 46), ("age", "Age", 42),
               ("pay", "Pay", 64), ("lvl", "Level", 64))

    def pfacts(e, k):
        """(overall 0-100, age, pay or None) for the lists"""
        try:
            v, _, age, _, _ = e._trade_facts(k)
        except Exception:
            v, age = 0, None
        c = None
        try:
            c = e.contract(k)
        except Exception:
            pass
        return round(100 * v), age, (c[0] if c else None)

    def ptable(parent, height=14, multi=False, level=False, on_select=None):
        cols = [c for c in PT_COLS if level or c[0] != "lvl"]
        tv = ttk.Treeview(parent, columns=[c[0] for c in cols], show="headings", height=height,
                          selectmode="extended" if multi else "browse")
        pt = dict(tree=tv, rows={}, order=[], sort=("ovr", True), multi=multi)
        for c_, t_, w_ in cols:
            tv.heading(c_, text=t_, command=lambda c_=c_: psort(pt, c_))
            tv.column(c_, width=w_, stretch=False, anchor="w" if c_ in ("name", "lvl") else "center")
        if multi:  # (a click picks or unpicks, as the old lists did)
            def click(ev):
                if tv.identify_region(ev.x, ev.y) not in ("cell", "tree"):
                    return None
                iid = tv.identify_row(ev.y)
                if iid:
                    (tv.selection_remove if iid in tv.selection() else tv.selection_add)(iid)
                    tv.focus(iid)
                return "break"
            tv.bind("<Button-1>", click)
        if on_select:
            tv.bind("<<TreeviewSelect>>", lambda _: on_select(), add="+")
        tv.bind("<Double-1>", lambda ev: tv.identify_row(ev.y) and player_card(int(tv.identify_row(ev.y)),
                                                                                  tv.winfo_toplevel()))

        def menu(ev):
            iid = tv.identify_row(ev.y)
            if not iid:
                return
            m = tk.Menu(tv, tearoff=0)
            m.add_command(label="Player card...", command=lambda: player_card(int(iid), tv.winfo_toplevel()))
            try:
                m.tk_popup(ev.x_root, ev.y_root)
            finally:
                m.grab_release()
        tv.bind("<Button-3>", menu)
        return pt

    def pset(pt, e, keys, levels=None, keep=()):
        """the list's players: keys, with levels {key: level}; keep: keys to show as picked"""
        pt["rows"] = {}
        for k in keys:
            ovr, age, pay = pfacts(e, k)
            pt["rows"][k] = dict(pos=E.PRIMARY.get(e.positions(k)[0], ""), name=e.name(k), ovr=ovr, age=age,
                                 pay=pay, lvl=(levels or {}).get(k, ""))
        prender(pt, keep)

    def psort(pt, col):
        c, desc = pt["sort"]
        pt["sort"] = (col, not desc if c == col else col in ("ovr", "pay"))
        prender(pt, pt["tree"].selection())

    def prender(pt, keep=()):
        tv = pt["tree"]
        col, desc = pt["sort"]
        keep = {str(k) for k in keep}
        tv.delete(*tv.get_children())
        none_last = (lambda v: (v is None, v)) if not desc else (lambda v: (v is not None, v))
        order = sorted(pt["rows"], key=lambda k: none_last(pt["rows"][k][col] if col != "name" else
                                                           pt["rows"][k]["name"].split()[-1]), reverse=desc)
        pt["order"] = order
        for k in order:
            r = pt["rows"][k]
            vals = [r["pos"], r["name"], r["ovr"], "" if r["age"] is None else r["age"],
                    "" if r["pay"] is None else f"${r['pay'] / 1e6:.1f}M"]
            if "lvl" in tv["columns"]:
                vals.append(r["lvl"])
            tv.insert("", "end", iid=str(k), values=vals)
        for c_, t_, _ in PT_COLS:
            if c_ in tv["columns"]:
                tv.heading(c_, text=t_ + ((" \u25be" if desc else " \u25b4") if c_ == col else ""))
        sel = [i for i in keep if tv.exists(i)]
        if sel:
            tv.selection_set(sel)

    def ppicked(pt):
        return [int(i) for i in pt["tree"].selection()]

    def player_card(k, over=None):
        """everything about one player, as the game's Player Info shows it: his picture, info, contract, ratings and
        stats year by year"""
        try:
            e, db_ = editor(), database()
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        import news05 as N_
        # (over: the window it's opened from, the Trade Finder say: the card goes on top of it, and if that window
        # holds the input, as the Trade Finder does, the card holds it while it's open and gives it back after)
        owner = over or frm.winfo_toplevel()
        w = tk.Toplevel(owner)
        w.title(e.name(k))
        w.transient(owner)
        w.resizable(False, False)
        try:
            held = w.grab_current()
        except Exception:
            held = None
        if held is not None:
            w.grab_set()

            def give_back(ev):
                if ev.widget is w:
                    try:
                        held.grab_set()
                    except Exception:
                        pass
            w.bind("<Destroy>", give_back, add="+")
        f = ttk.Frame(w, padding=14)
        f.pack(fill="both", expand=True)
        top_ = ttk.Frame(f)
        top_.grid(row=0, column=0, sticky="we")
        pic = ttk.Label(top_)
        pic.grid(row=0, column=0, rowspan=4, sticky="nw", padx=(0, 14))
        try:
            n = N_.photo_of(db_, k) if db_ else None
            try:  # (the portrait goes with the game's database row for the key: a player on a recycled record, a
                # draftee or a created player, isn't the one in it, so no portrait rather than someone else's)
                if n is not None and str(db_.players[k].get(1, "")).strip().lower() != e.first_last(k)[1].strip().lower():
                    n = None
            except Exception:
                pass
            if n is not None:
                import potd, base64
                from PIL import Image
                im = potd.picture(root, {"photo": "%04d.xsh" % n})
                buf = io.BytesIO()
                im.resize((96, 96), Image.LANCZOS).save(buf, format="PNG")
                pic.picture = tk.PhotoImage(data=base64.b64encode(buf.getvalue()))
                pic.configure(image=pic.picture)
        except Exception:
            pass
        info = e.info(k)
        p1, p2 = e.positions(k)
        ovr, age, _ = pfacts(e, k)
        blk = e.save.get("placed", {}).get(k)
        where = "Free agent"
        try:
            if blk is not None and db_:
                teams = e.team_keys()
                where = (db_.club(db_.franchises[blk]) if blk < 30 else
                         f"{db_.levels.get(teams[blk], '')} {db_.club(teams[blk])}".strip())
        except Exception:
            pass
        stars = min(int((e.save.get("stars") or {}).get(k, 0)) + 1, 5)
        ttk.Label(top_, text=f"{e.name(k)}   #{info['number']}", font=("Segoe UI", 12, "bold")).grid(
            row=0, column=1, sticky="w")
        sec = E.SECONDARY.get(p2, "")
        ttk.Label(top_, text=f"{E.PRIMARY.get(p1, '')}" + (f" / {sec}" if sec and sec != "None" else "")
                  + f"   \u00b7   {where}").grid(row=1, column=1, sticky="w")
        ht = info["height"]
        ttk.Label(top_, foreground="#555", text=(
            f"Bats {E.BATS[info['bats']]}, throws {E.THROWS[info['throws']]}   \u00b7   {ht // 12}'{ht % 12}\", "
            f"{info['weight']} lb   \u00b7   age {age}" + (f" (born {info['born']:%b %d, %Y})" if info["born"] else "")
        )).grid(row=2, column=1, sticky="w")
        ttk.Label(top_, text=f"Overall {ovr}   \u00b7   " + "\u2605" * stars + "\u2606" * (5 - stars)).grid(
            row=3, column=1, sticky="w")
        nb = ttk.Notebook(f)
        nb.grid(row=1, column=0, sticky="we", pady=(12, 0))

        def page(title):
            p = ttk.Frame(nb, padding=10)
            nb.add(p, text=title)
            return p

        def grid_rows(p, rows, cols=2):
            for i, (a, b) in enumerate(rows):
                r_, c_ = i // cols, (i % cols) * 2
                ttk.Label(p, text=a, foreground="#555").grid(row=r_, column=c_, sticky="w", padx=(0, 10), pady=1)
                ttk.Label(p, text=str(b)).grid(row=r_, column=c_ + 1, sticky="w", padx=(0, 28), pady=1)
        # Contract
        p = page("Contract")
        rows = []
        try:
            c = e.contract(k)
            rows.append(("Pay", f"${c[0] / 1e6:.1f}M a year" if c else "No contract"))
            rows.append(("Years left", c[1] if c else "\u2014"))
        except Exception:
            pass
        try:
            s_ = e.status(k)
            rows.append(("Status", f"{s_['level']} {s_['role']}"))
        except Exception:
            pass
        try:
            rows.append(("Personality", N_.PERSONALITIES[e.personality(k)]))
        except Exception:
            pass
        try:
            a_ = e.asking(k)
            if a_:
                lo, hi = (f"${v / 1e6:.1f}M" for v in a_["least"])
                rows.append(("Would ask for", f"${a_['ask'] / 1e6:.1f}M (least {lo if lo == hi else lo + '-' + hi})"))
        except Exception:
            pass
        try:
            r = e.playing_time(k, *N_.playing_time_marks(root))
            if r and not r["early"]:
                rows.append(("Happiness", f"{r['happy']}/100"))
                rows.append(("Playing time", f"{r['earned']} ({r['feel']})"))
        except Exception:
            pass
        try:
            inj = e.injury(k)
            if inj:
                rows.append(("Injured", f"{inj[1]} days" if isinstance(inj, tuple) else inj))
        except Exception:
            pass
        grid_rows(p, rows)
        # Ratings
        p = page("Ratings")
        pit = p1 in E.PITCHER
        if pit:
            try:
                pr = e.pitches(k)
                rows = [("Stamina", pr["stamina"]), ("Fastball control", pr["fastball"]["control"]),
                        ("Fastball velocity", f"{pr['fastball']['velocity']} mph")]
                grid_rows(p, rows, cols=3)
                hdr = ttk.Frame(p)
                hdr.grid(row=2, column=0, columnspan=6, sticky="w", pady=(10, 0))
                for c_, t_ in enumerate(("Pitch", "Movement", "Control", "Velocity")):
                    ttk.Label(hdr, text=t_, foreground="#555", width=18 if c_ == 0 else 10).grid(row=0, column=c_,
                                                                                               sticky="w")
                for i, q in enumerate(x for x in pr["pitches"] if x):
                    for c_, v in enumerate((q["name"].capitalize(), N_._rating_15(q["movement"]), q["control"],
                                            f"{q['velocity']} mph")):
                        ttk.Label(hdr, text=str(v), width=18 if c_ == 0 else 10).grid(row=i + 1, column=c_,
                                                                                     sticky="w")
            except Exception:
                pass
        else:
            try:
                r = e.ratings(k)
                names = (("Contact vs LHP", "contact_l"), ("Contact vs RHP", "contact_r"), ("Power vs LHP", "power_l"),
                         ("Power vs RHP", "power_r"), ("Speed", "speed"), ("Fielding", "fielding"),
                         ("Range", "range"), ("Throwing strength", "arm"), ("Throwing accuracy", "accuracy"),
                         ("Durability", "durability"), ("Stealing aggressiveness", "stealing"),
                         ("Baserunning", "baserunning"))
                grid_rows(p, [(a, r[b]) for a, b in names], cols=2)
            except Exception:
                pass
        # Stats: year by year (the player history's last 16 seasons) and his career
        p = page("Stats")
        hist = (e.save.get("history") or {}).get(k) or []
        hist = [h for h in hist if h["batter"] != pit]
        club = lambda t: (db_.club(db_.franchises[t]) if db_ and t < len(db_.franchises) else "")
        # OPS+ and ERA+ against his league that season (not park-adjusted; the dynasty's seasons only: the real ones
        # before it don't keep walks); the career's over his seasons when the history holds all of it
        try:
            norms = N_.league_norms(e.save.get("history") or {}, db_) if db_ else {}
        except Exception:
            norms = {}

        def norm_of(h):
            t_ = db_.franchises[h["team"]] if db_ and h["team"] < len(db_.franchises) else None
            return norms.get((h["year"], int(db_.teams.get(t_, {}).get(4, -1)))) if t_ is not None else None

        def plus(s, nm):
            s = collections.Counter(s)
            try:
                v = (N_.era_plus(s, nm) if pit else N_.ops_plus(s, nm)) if nm else None
            except Exception:
                v = None
            return "-" if v is None else v

        if pit:
            heads = ("Year", "Team", "G", "W", "L", "SV", "IP", "ERA", "ERA+", "SO", "BB")

            def line(s, nm=None):
                ip = s.get("outs", 0)
                era = f"{9 * s.get('er', 0) * 3 / ip:.2f}" if ip else "-"
                return (s.get("g", 0), s.get("w", 0), s.get("l", 0), s.get("sv", 0), f"{ip // 3}.{ip % 3}", era,
                        plus(s, nm), s.get("so", 0), s.get("bb", 0))
        else:
            heads = ("Year", "Team", "G", "AB", "H", "HR", "RBI", "R", "SB", "AVG", "OPS+")

            def line(s, nm=None):
                ab = s.get("ab", 0)
                avg = f"{s.get('h', 0) / ab:.3f}".lstrip("0") if ab else "-"
                return (s.get("g", 0), ab, s.get("h", 0), s.get("hr", 0), s.get("rbi", 0), s.get("r", 0),
                        s.get("sb", 0), avg, plus(s, nm))

        def career_norm(rows):
            """the league's line weighted by his playing time each season, or None (a season without one)"""
            tot, out = 0, collections.Counter()
            for h in rows:
                nm = norm_of(h)
                if not nm:
                    return None
                st = h["stats"]
                wt = st.get("outs", 0) if pit else st.get("ab", 0) + st.get("bb", 0) + st.get("sf", 0)
                tot += wt
                for q in ("obp", "slg", "era"):
                    out[q] += nm[q] * wt
            return {q: v / tot for q, v in out.items()} if tot else None
        tv = ttk.Treeview(p, columns=heads, show="headings", height=min(max(len(hist) + 1, 4), 14))
        for h_ in heads:
            tv.heading(h_, text=h_)
            tv.column(h_, width=96 if h_ == "Team" else 50, stretch=False, anchor="w" if h_ == "Team" else "center")
        for h in hist:
            tv.insert("", "end", values=(h["year"], club(h["team"]), *line(h["stats"], norm_of(h))))
        car = (e.save.get("careers") or {}).get("pit" if pit else "bat", {}).get(k)
        if car:
            whole = collections.Counter()
            for h in hist:
                whole.update(h["stats"])
            q_ = "outs" if pit else "ab"
            full = hist and whole[q_] == car.get(q_, 0)  # (his history is his whole career: its rate stats too)
            tv.insert("", "end", values=("Career", "", *line(whole if full else car,
                                                             career_norm(hist) if full else None)))
        tv.grid(row=0, column=0, sticky="w")
        if hist:
            ttk.Label(p, text=f"{'ERA+' if pit else 'OPS+'}: 100 is league average. Dynasty seasons only (the game's "
                      "real seasons don't keep enough stats).", foreground="#555").grid(row=1, column=0, sticky="w",
                                                                                    pady=(4, 0))
        if not hist and not car:
            ttk.Label(p, text="No big-league stats yet.", foreground="#555").grid(row=1, column=0, sticky="w")
        ttk.Button(f, text="Close", command=w.destroy).grid(row=2, column=0, sticky="e", pady=(10, 0))
        w.bind("<Escape>", lambda _: w.destroy())

    # ---- trade ---------------------------------------------------------------------------------------------------
    # (two organizations, up to three players a side from any level, each taking the other's roster spot; into the
    # game's trade log, so the game and League News have it as a trade)
    xf = ttk.Frame(book, padding=10)
    book.add(xf, text="Trade")
    xsides = []
    for c in range(2):
        xf.columnconfigure(c, weight=1)
        side = ttk.Frame(xf)
        side.grid(row=0, column=c, sticky="nw", padx=(0, 16))
        club = tk.StringVar()
        top_ = ttk.Frame(side)
        top_.pack(anchor="w")
        cbox = ttk.Combobox(top_, textvariable=club, state="readonly", width=16)
        cbox.pack(side="left")
        lvl = tk.StringVar()
        lbox = ttk.Combobox(top_, textvariable=lvl, state="readonly", width=16)
        lbox.pack(side="left", padx=(6, 0))
        pt = ptable(side, height=16, multi=True, on_select=lambda c=c: (xpick(c), xjudge_update()))
        lst = pt["tree"]
        lst.pack(anchor="w", pady=(4, 0))
        picked_l = ttk.Label(side, text="", foreground="#555", wraplength=380, justify="left")
        picked_l.pack(anchor="w", pady=(2, 0))
        # (picks kept across levels: a big-leaguer and a prospect can go in one trade)
        xsides.append(dict(club=club, box=cbox, lvl=lvl, lbox=lbox, lst=lst, pt=pt, keys=[], blocks=[], picked=[],
                           picked_l=picked_l))
    # (the buttons right under the lists, then the CPU's answer and the payrolls, then a short note)
    xbar = ttk.Frame(xf)
    xbar.grid(row=1, column=0, columnspan=2, sticky="we", pady=(8, 0))
    # (the CPU's answer and the payrolls as a small table, a row a club, and a line for what stops the trade)
    xjudge = ttk.Frame(xf)
    xjudge.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))
    ttk.Label(xf, foreground="#666", wraplength=760, justify="left", text=(
        "Up to three a side, the same number each way. Players swap roster spots, MLB and farm alike. "
        "Double-click a player for his card.")).grid(row=3, column=0, columnspan=2, sticky="w", pady=(10, 0))
    xgo = ttk.Button(xbar, text="Make trade")
    xfind = ttk.Button(xbar, text="Trade Finder...")
    xfind.pack(side="left")
    xgo.pack(side="left", padx=(8, 0))  # (the two side by side)

    def first_club(tab):
        """your club's name the first time this tab sees the picked save (a dynasty's or owner mode's: the club the
        save says you control), else None: a club picked after that stays while you're in the same save"""
        try:
            folder = saves[box.current()]["folder"] if box.current() >= 0 and saves else None
        except Exception:
            folder = None
        if not folder or st.get("first_" + tab) == folder:
            return None
        st["first_" + tab] = folder
        try:
            e, db_ = editor(), database()
            user = e.save.get("user")
            if user is None or not db_:
                return None
            i = next((i for i, f in enumerate(db_.franchises[:30]) if db_.org_of.get(f, f) == user or f == user), None)
            return db_.club(db_.franchises[i]) if i is not None else None
        except Exception:
            return None

    def xclubs():
        """the big-league clubs in the game's order (a club's place in it is its number, as the editor takes
        it); the dropdowns show them alphabetically (abc)"""
        db_ = database()
        return [db_.club(k) for k in db_.franchises[:30]] if db_ else []

    abc = lambda names: sorted(names, key=lambda n: n.lower().replace(" ", ""))  # (letter by letter: Reds, Red Sox)

    def xlevels(i):
        """the club's levels in the level box: its big-league club and, in a dynasty or owner mode, its farm
        teams"""
        sd = xsides[i]
        names = xclubs()
        sd["blocks"], labels = [], []
        sd["picked"] = []
        if sd["club"].get() in names:
            c_ = names.index(sd["club"].get())
            sd["blocks"], labels = [c_], ["MLB"]
            try:
                e, db_ = editor(), database()
                if not e.rosters:
                    teams = e.team_keys()
                    for f_ in e.farm(c_, db_):
                        lv = db_.levels.get(teams[f_], "")
                        nm = db_.club(teams[f_]).replace("?", "")
                        sd["blocks"].append(f_)
                        labels.append(f"{lv} {nm}".strip() or "Farm team")
            except Exception:
                pass
        sd["lbox"].configure(values=labels)
        sd["lvl"].set(labels[0] if labels else "")
        xfill(i)

    def xpicked(i):
        sd = xsides[i]
        try:
            e = editor()
            sd["picked_l"].configure(text=("Selected: " + ", ".join(e.name(k) for k in sd["picked"]))
                                     if sd["picked"] else "")
        except Exception:
            sd["picked_l"].configure(text="")

    def xfill(i):
        sd = xsides[i]
        sd["keys"] = []
        labels = list(sd["lbox"].cget("values") or ())
        if not sd["blocks"] or sd["lvl"].get() not in labels:
            sd["lst"].delete(*sd["lst"].get_children())
            return xpicked(i)
        blk = sd["blocks"][labels.index(sd["lvl"].get())]
        try:
            e = editor()
            keys = [k for k in e.roster(blk) if k and k != 0xFFFFFFFF]
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        sd["keys"] = keys
        sd["filling"] = True
        pset(sd["pt"], e, keys, keep=[k for k in sd["picked"] if k in keys])
        sd["filling"] = False
        xpicked(i)

    def xpick(i):
        """the list's picks into the side's picks (others, from other levels, kept)"""
        sd = xsides[i]
        if sd.get("filling"):
            return
        here = set(sd["keys"])
        now = ppicked(sd["pt"])
        sd["picked"] = [k for k in sd["picked"] if k not in here] + now
        xpicked(i)

    def xload():
        names = xclubs()
        # (a save picked for the first time: your club on the left, as the game's trade screen has it)
        mine = first_club("trade")
        if mine in names:
            xsides[0]["club"].set(mine)
            if xsides[1]["club"].get() in (mine, "") or xsides[1]["club"].get() not in names:
                xsides[1]["club"].set(names[1] if mine == names[0] else names[0])
        for i, sd in enumerate(xsides):
            sd["box"].configure(values=abc(names))
            if sd["club"].get() not in names and names:
                sd["club"].set(names[i])
            xlevels(i)

    def xjudge_show(rows=(), notes=(), heads=("", "CPU would", "Payroll after", "Budget")):
        """the answer table: rows [(club, cpu, payroll, budget, colour of the payroll)], then notes [(text,
        colour)] a line each"""
        for w_ in xjudge.winfo_children():
            w_.destroy()
        r_ = 0
        if rows:
            money = any(row[2] for row in rows)  # (a roster save has no payrolls: no columns for them)
            for c_, h_ in enumerate(heads if money else heads[:2]):
                ttk.Label(xjudge, text=h_, foreground="#666").grid(row=0, column=c_, sticky="w", padx=(0, 24))
            for r_, (club_, cpu_, pay_, bud_, col_) in enumerate(rows, 1):
                cells = ((club_, "#333"), cpu_, (pay_, col_), (bud_, "#333"))
                for c_, (t_, fg_) in enumerate(cells if money else cells[:2]):
                    ttk.Label(xjudge, text=t_, foreground=fg_).grid(row=r_, column=c_, sticky="w", padx=(0, 24))
        for i_, (t_, fg_) in enumerate(notes):
            ttk.Label(xjudge, text=t_, foreground=fg_, wraplength=760, justify="left").grid(
                row=r_ + 1 + i_, column=0, columnspan=4, sticky="w", pady=(6 if i_ == 0 else 0, 0))

    def xjudge_update(*_):
        """each club's answer, if the CPU ran it (the game's check, with Fair Trades on), and its payroll after
        against its budget"""
        names = xclubs()
        picks = [list(sd["picked"]) for sd in xsides]
        if not picks[0] or not picks[1]:
            return xjudge_show()
        if len(picks[0]) != len(picks[1]):
            return xjudge_show(notes=[("Pick the same number of players on each side.", "#a33")])
        try:
            e = editor()
            ab = [names.index(sd["club"].get()) for sd in xsides]
            fair = (e.options() or {}).get("fair_trades", True)
            try:
                b_ = e.trade_budgets(database(), picks[0], picks[1]) or [None, None]
            except Exception:
                b_ = [None, None]
            m = lambda v: f"${v / 1e6:.1f}M"
            rows, notes = [], []
            for i in (0, 1):
                who = xsides[i]["club"].get()
                if not fair:
                    cpu = ("Accept", "#1a7f37")
                else:
                    v = e.cpu_view(ab[i], picks[1 - i], picks[i])
                    why = {"injured": "injured player", "value": f"gets {v['gain']:.2f}, gives {v['loss']:.2f}"}.get(
                        v["why"], "gives up its best player")
                    cpu = (f"Accept (gets {v['gain']:.2f}, gives {v['loss']:.2f})", "#1a7f37") if v["ok"] else \
                        (f"Decline ({why})", "#a33")
                r = b_[i] if i < len(b_) else None
                if r:
                    over = r["over"]
                    rows.append((who, cpu, m(r["after"]) + (" (over)" if over else ""),
                                 "no limit (owner)" if r["exempt"] else m(r["budget"]), "#a33" if over else "#333"))
                else:
                    rows.append((who, cpu, "", "", "#333"))
            if not fair:
                notes.append(("Fair Trades is off: the CPU takes any trade that leaves both rosters legal.", "#555"))
            over = [r["team"] for r in b_ if r and r["over"]]
            if over:
                notes.append((f"Over budget ({', '.join(over)}): the game won't allow this trade with Budgets on.",
                              "#a33"))
            elif fair and any(b_) and not any(r and r["checked"] for r in b_):
                notes.append(("Budgets is off: payrolls don't limit trades.", "#555"))
        except Exception:
            return xjudge_show()
        xjudge_show(rows, notes)

    for i, sd in enumerate(xsides):
        sd["box"].bind("<<ComboboxSelected>>", lambda _, i=i: (xlevels(i), xjudge_update()))
        sd["lbox"].bind("<<ComboboxSelected>>", lambda _, i=i: xfill(i))

    def xtrade():
        names = xclubs()
        picks = [list(sd["picked"]) for sd in xsides]
        if not deadline_ok(xf) or not budget_ok(xf, picks[0], picks[1]):
            return say("No trade made.")
        try:
            e = editor()
            a, b = (names.index(sd["club"].get()) for sd in xsides)
            db_ = database()
            e.trade(a, picks[0], b, picks[1], db_.franchises, db=None if e.rosters else db_)
            e.write(root, "Save Editor - trade")
        except Exception as ex:
            return say(f"Nothing was changed: {ex}.", "#a33")
        load_saves()
        xload()
        say(e.changed[-1][7:].replace(" for ", " traded for ", 1) + ". The old save is in Saves > Backups.", "#1a7f37")

    xgo.configure(command=xtrade)

    def budget_ok(parent, give, get):
        """a club over its budget after the trade: ask whether to make it anyway"""
        try:
            b_ = editor().trade_budgets(database(), give, get)
        except Exception:
            b_ = None
        over = [r for r in (b_ or []) if r and r["over"]]
        if not over:
            return True
        from tkinter import messagebox
        m = lambda v: f"${v / 1e6:.1f}M"
        return messagebox.askyesno("Over budget", "\n".join(
            f"The {r['team']} would go over budget: {m(r['after'])} payroll, {m(r['budget'])} budget." for r in over)
            + "\n\nBudgets is on in this dynasty, so the game wouldn't allow this trade. Make it anyway?", parent=parent)

    def deadline_ok(parent):
        """past the trade deadline: ask whether to make the trade anyway"""
        try:
            dl = editor().past_deadline()
        except Exception:
            dl = None
        if not dl:
            return True
        from tkinter import messagebox
        return messagebox.askyesno("Past the trade deadline", (
            f"It's past the trade deadline ({dl.strftime('%B')} {dl.day}). Make this trade anyway?"), parent=parent)

    def trade_finder():
        """pick players to give and/or get; it fills in the rest with trades the other club's CPU would take (the
        game's check, with Fair Trades on), the best for you first"""
        db_ = database()
        names = xclubs()
        if not db_ or not names:
            return say("Trade Finder needs the game's database (its club names).", "#a33")
        try:
            e = editor()
            e.team_keys()
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        w = tk.Toplevel(xf.winfo_toplevel())
        w.title("Trade Finder")
        w.transient(xf.winfo_toplevel())
        f = ttk.Frame(w, padding=12)
        f.pack(fill="both", expand=True)
        head_ = ttk.Frame(f)
        head_.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        ttk.Label(head_, wraplength=640, justify="left", text=(
            "Pick players to give, to get, or both. Trade Finder fills in trades the other club would accept (by the "
            "game's trade check, with Fair Trades on), up to three a side.")).pack(anchor="w")
        ttk.Label(head_, wraplength=640, justify="left", foreground="#555", text=(
            "\u2022  OVR is the overall the game rates players by for contracts and trades. Double-click a player "
            "for his card.\n"

            "\u2022  With two or more a side, the CPU won't give up its best player for less.\n"
            "\u2022  The CPU prizes youth and low salaries, so it often gives up older, pricey stars.")).pack(
            anchor="w", pady=(4, 0))
        sides = []
        for c, (label, start) in enumerate((("You'd give", xsides[0]["club"].get()),
                                             ("You want", xsides[1]["club"].get()))):
            col = ttk.Frame(f)
            col.grid(row=1, column=c, sticky="nsw", padx=(0, 12))
            ttk.Label(col, text=label, font=("Segoe UI", 9, "bold")).pack(anchor="w")
            club = tk.StringVar(value=start if start in names else names[c])
            box = ttk.Combobox(col, textvariable=club, values=abc(names), state="readonly", width=24)
            box.pack(anchor="w", pady=(2, 4))
            sel_l = ttk.Label(col, text="", foreground="#555", wraplength=420, justify="left")
            sel_l.pack(side="bottom", anchor="w", pady=(2, 0))  # (as the Trade tab: who's picked, under the list)
            pt = ptable(col, height=14, multi=True, level=True,
                        on_select=lambda c=c: sides[c]["sel_l"].configure(text=(
                            "Selected: " + ", ".join(e.name(k) for k in ppicked(sides[c]["pt"])))
                            if ppicked(sides[c]["pt"]) else ""))
            pt["tree"].pack(anchor="w", fill="y", expand=True)  # (the lists give way on a small screen)
            sides.append(dict(club=club, box=box, pt=pt, keys=[], sel_l=sel_l))
        teams = e.team_keys()

        def fill(i):
            sd = sides[i]
            org = e.org_blocks(names.index(sd["club"].get()), db_)
            sd["keys"] = [(k, org[k]) for k in org]
            pset(sd["pt"], e, list(org), levels={k: ("MLB" if b < 30 else db_.levels.get(teams[b], "Farm"))
                                                 for k, b in org.items()})
        for i, sd in enumerate(sides):
            sd["box"].bind("<<ComboboxSelected>>", lambda _, i=i: (fill(i), sides[i]["sel_l"].configure(text="")))
            fill(i)
        opts = ttk.LabelFrame(f, text="Options", padding=(10, 6))
        opts.grid(row=2, column=0, columnspan=2, sticky="we", pady=(12, 0))
        pool, order = tk.StringVar(value="any"), tk.StringVar(value="best")
        for r_, (lab, var, choices) in enumerate((
                ("Fill in with", pool, (("any", "Anyone"), ("mlb", "MLB players only"),
                                        ("prospects", "Prospects only"))),
                ("Show first", order, (("best", "Best for you"), ("fewest", "Fewest players"))))):
            ttk.Label(opts, text=lab, width=12).grid(row=r_, column=0, sticky="w", pady=2)
            for c_, (v, t) in enumerate(choices):
                ttk.Radiobutton(opts, text=t, value=v, variable=var).grid(row=r_, column=1 + c_, sticky="w",
                                                                         padx=(0, 14), pady=2)
        found = tk.Listbox(f, height=8, width=100, exportselection=False)
        found.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=(12, 0))
        f.rowconfigure(1, weight=3)
        f.rowconfigure(3, weight=1)
        info = ttk.Label(f, text="", foreground="#555", wraplength=640, justify="left")
        info.grid(row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))
        res = []
        short = lambda ks: ", ".join(e.name(k) for k in ks)

        def find():
            found.delete(0, "end")
            res.clear()
            you, them = (names.index(sd["club"].get()) for sd in sides)
            give = ppicked(sides[0]["pt"])
            want = ppicked(sides[1]["pt"])
            if you == them:
                return info.configure(text="Pick two different clubs.", foreground="#a33")
            try:
                r = e.find_trades(you, them, give, want, db_, pool.get(), limit=20)
            except Exception as ex:
                return info.configure(text=str(ex)[:1].upper() + str(ex)[1:] + ".", foreground="#a33")
            if order.get() == "fewest":
                r.sort(key=lambda t: (len(t["give"]), -t["net"]))
            res.extend(r)
            for t in r:
                found.insert("end", f"Give: {short(t['give'])}    \u2192    Get: {short(t['want'])}")
            them_n = sides[1]["club"].get()
            info.configure(foreground="#555", text=(
                f"{len(r)} trade{'s' if len(r) != 1 else ''} the {them_n} would take. Pick one to see it." if r else
                f"No trade the {them_n} would take from these. Try more players, or Anyone."))

        def show(*_):
            sel = found.curselection()
            if not sel:
                return
            t = res[sel[0]]
            farm = {k for sd in sides for k, blk in sd["keys"] if blk >= 30}
            info.configure(foreground="#555", text=(
                f"The {sides[1]['club'].get()} get {t['gain']:.2f} in trade value for {t['loss']:.2f}. Your "
                f"overall: {100 * t['net']:+.0f}."
                + (" Prospects swap levels: use Call Ups/Send Downs after." if farm & set(t["give"] + t["want"])
                   else "")))
        found.bind("<<ListboxSelect>>", show)

        def make():
            sel = found.curselection()
            if not sel:
                return info.configure(text="Pick a trade first.", foreground="#a33")
            t = res[sel[0]]
            you, them = (names.index(sd["club"].get()) for sd in sides)
            if not deadline_ok(w) or not budget_ok(w, t["give"], t["want"]):
                return info.configure(text="No trade made.", foreground="#555")
            try:
                e2 = editor()
                e2.trade(you, t["give"], them, t["want"], db_.franchises, db=db_)
                e2.write(root, "Save Editor - trade")
            except Exception as ex:
                return info.configure(text=f"Nothing was changed: {ex}.", foreground="#a33")
            w.destroy()
            load_saves()
            xload()
            say(e2.changed[-1][7:].replace(" for ", " traded for ", 1) + ". The old save is in Saves > Backups.",
                "#1a7f37")
        bar = ttk.Frame(f)
        bar.grid(row=5, column=0, columnspan=2, sticky="we", pady=(10, 0))
        ttk.Button(bar, text="Find trades", command=find).pack(side="left")
        ttk.Button(bar, text="Close", command=w.destroy).pack(side="right")
        ttk.Button(bar, text="Make this trade", command=make).pack(side="right", padx=(0, 6))
        w.grab_set()

    xfind.configure(command=trade_finder)
    book.bind("<<NotebookTabChanged>>", lambda _: book.select() == str(xf) and xload(), add="+")

    # ---- details: tendencies and spray against each hand; his look (E.DETAILS; its discipline, bunting, star power and
    # prospect are on the Ratings tab, a pitcher's pickoff and delivery on the Pitching tab) -------------------------
    df = ttk.Frame(pbook, padding=8)
    pbook.add(df, text="Details")
    df.columnconfigure(1, weight=1)
    dlist, dfound, dchosen = slist, sfound, schosen
    dbody = ttk.Frame(df)
    dbody.grid(row=2, column=0, columnspan=2, sticky="nw", pady=(4, 0))
    dvars, dwidgets = {}, {}

    def dspin(parent, name, r, c, width=4):
        _, label, where, bit, w_, kind = E.DETAIL[name]
        v = tk.StringVar() if kind != "b" else tk.BooleanVar()
        top = 100 if kind in ("r", "%") else (1 << w_) - 1
        wd = ttk.Checkbutton(parent, variable=v) if kind == "b" else \
            names_of(ttk.Combobox(parent, textvariable=v, values=E.named_list(name), width=16), name) if name in E.NAMED else \
            ttk.Spinbox(parent, textvariable=v, from_=0, to=top, width=width)
        wd.grid(row=r, column=c, padx=2, pady=1, sticky="w")
        dvars[name], dwidgets[name] = v, wd
        return wd

    def dsection(col, title):
        fr = ttk.LabelFrame(dbody, text=title, padding=(6, 2))
        fr.grid(row=0, column=col, sticky="nw", padx=(0, 8))
        return fr

    tend = dsection(0, "Tendencies (vs RHP / vs LHP)")
    for c, t in enumerate(("Fastball", "Slow brk", "Hard brk")):
        ttk.Label(tend, text=t, foreground="#666").grid(row=0, column=1 + c, columnspan=1)
    r = 1
    for h, ht in (("R", "RHP"), ("L", "LHP")):
        for a_, an in (("chase", "Chases"), ("take", "Takes"), ("miss", "Misses")):
            ttk.Label(tend, text=f"{an} {ht}").grid(row=r, column=0, sticky="w")
            for c, p_ in enumerate(("fb", "slow", "hard")):
                dspin(tend, f"{a_}_{p_}_{h}", r, 1 + c)
            r += 1
    spray = dsection(1, "Spray chart (%)")
    ttk.Label(spray, text="RHP", foreground="#666").grid(row=0, column=1)
    ttk.Label(spray, text="LHP", foreground="#666").grid(row=0, column=2)
    for r, (p_, pn) in enumerate((("lf", "To left"), ("cf", "To center"), ("rf", "To right"), ("hr", "Home runs"),
                                  ("fly", "Fly balls"), ("ld", "Line drives"), ("gb", "Grounders")), start=1):
        ttk.Label(spray, text=pn).grid(row=r, column=0, sticky="w")
        dspin(spray, f"{p_}_R", r, 1)
        dspin(spray, f"{p_}_L", r, 2)
    looks = ttk.LabelFrame(dbody, text="Look (numbers are the game's)", padding=(6, 2))
    looks.grid(row=1, column=0, columnspan=3, sticky="nw", pady=(6, 0))
    look_names = [d[0] for d in E.DETAILS if d[2] == "rec" and d[0] not in ("discipline", "bunting", "starpower",
                                                                          "prospect")]
    for i, name in enumerate(look_names):
        r, c = divmod(i, 4)
        ttk.Label(looks, text=E.DETAIL[name][1]).grid(row=r, column=2 * c, sticky="w", padx=(0 if c == 0 else 10, 2))
        dspin(looks, name, r, 2 * c + 1)
    dbar = ttk.Frame(df)
    dbar.grid(row=3, column=0, columnspan=2, sticky="we", pady=(6, 0))
    ttk.Label(dbar, foreground="#666", text="Ratings show as the game shows them (0-99). Each spray chart's "
              "directions make 100%, and so do its home runs, fly balls, line drives and grounders.",
              wraplength=440, justify="left").pack(side="top", anchor="w")
    dsave = ttk.Button(dbar, text="Save details", state="disabled")
    dsave.pack(side="top", anchor="w", pady=(8, 0))

    def dshow(*_):
        k = dchosen()
        if k is None:
            return
        try:
            e = editor()
            d = e.details(k)
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        st["dk"] = k
        for name, v in dvars.items():
            if name in d:
                v.set(E.named(name, d[name]) if name in E.NAMED else d[name])
                dwidgets[name].state(["!disabled", "readonly"] if name in E.NAMED else ["!disabled"])
            else:
                v.set("" if not isinstance(v, tk.BooleanVar) else False)
                dwidgets[name].state(["disabled"])
        dsave.configure(state="normal")

    def dsave_go():
        try:
            e = editor()
            k = st["dk"]
            have = e.details(k)
            vals = {}
            for name, v in dvars.items():
                if name in have:
                    vals[name] = v.get() if isinstance(v, tk.BooleanVar) else E.named_value(name, v.get()) \
                        if name in E.NAMED else number(v, E.DETAIL[name][1], 1023)
            e.set_details(k, **vals)
            e.write(root, "Save Editor - details")
        except Exception as ex:
            return say(f"Nothing was changed: {ex}.", "#a33")
        load_saves()
        dshow()
        say(f"Saved {e.name(k)}'s details. The old save is in Saves > Backups.", "#1a7f37")

    shows[str(df)] = dshow
    dsave.configure(command=dsave_go)

    # ---- lineups and the pitching staff --------------------------------------------------------------------------
    # (a club's four lineups, each nine in batting order with their positions, its bench, and its staff's roles with
    # who starts next; drag to move, right-click for positions and swaps. Each role keeps its number of pitchers)
    lf = ttk.Frame(book, padding=10)
    book.add(lf, text="Lineups")
    ltop = ttk.Frame(lf)
    ltop.grid(row=0, column=0, columnspan=2, sticky="w")
    lclub, lwhich = tk.StringVar(), tk.StringVar(value=E.LINEUPS[0])
    ttk.Label(ltop, text="Club").pack(side="left")
    lclub_box = ttk.Combobox(ltop, textvariable=lclub, state="readonly", width=18)
    lclub_box.pack(side="left", padx=(8, 16))
    ttk.Label(ltop, text="Lineup").pack(side="left")
    lwhich_box = ttk.Combobox(ltop, textvariable=lwhich, values=list(E.LINEUPS), state="readonly", width=18)
    lwhich_box.pack(side="left", padx=(8, 0))
    lchem = ttk.Label(ltop, text="", foreground="#555")
    lchem.pack(side="left", padx=(16, 0))
    lcols = ttk.Frame(lf)
    lcols.grid(row=1, column=0, columnspan=2, sticky="nw", pady=(8, 0))
    ttk.Label(lcols, text="Batting order").grid(row=0, column=0, sticky="w")
    ltree = ttk.Treeview(lcols, columns=("n", "player", "pos", "ovr", "energy", "mood"), show="headings", height=9,
                         selectmode="browse")
    for c_, t_, w_ in (("n", "#", 28), ("player", "Player", 160), ("pos", "Pos", 40), ("ovr", "OVR", 44),
                       ("energy", "Energy", 54), ("mood", "Mood", 46)):
        ltree.heading(c_, text=t_)
        ltree.column(c_, width=w_, stretch=False, anchor="w" if c_ == "player" else "center")
    ltree.grid(row=1, column=0, sticky="w")
    ttk.Label(lcols, text="Bench").grid(row=2, column=0, sticky="w", pady=(6, 0))
    btree = ttk.Treeview(lcols, columns=("player", "pos", "ovr", "energy", "mood"), show="headings", height=4,
                         selectmode="browse")
    for c_, t_, w_ in (("player", "Player", 188), ("pos", "Pos", 40), ("ovr", "OVR", 44), ("energy", "Energy", 54),
                       ("mood", "Mood", 46)):
        btree.heading(c_, text=t_)
        btree.column(c_, width=w_, stretch=False, anchor="w" if c_ == "player" else "center")
    btree.grid(row=3, column=0, sticky="w")
    lbar = ttk.Frame(lcols)
    lbar.grid(row=4, column=0, sticky="we", pady=(8, 0))
    lposb = ttk.Button(lbar, text="Position \u25be")
    lposb.pack(side="left")
    lbenchb = ttk.Button(lbar, text="Swap with bench \u25be")
    lbenchb.pack(side="left", padx=(6, 0))
    lsave = ttk.Button(lbar, text="Save lineup", state="disabled")
    lsave.pack(side="right")
    # (the staff beside the lineup in one grid: its list as tall as the order and the bench together, both rows of
    # buttons on one line)
    ttk.Label(lcols, text="Pitching staff").grid(row=0, column=1, sticky="w", padx=(72, 0))
    stree = ttk.Treeview(lcols, columns=("role", "player", "next", "ovr", "stamina", "mood"),
                         show="headings", height=10, selectmode="browse")
    # (Stamina: a pitcher's stamina left against his rating, how tired he is; the hitters show Energy)
    for c_, t_, w_ in (("role", "Role", 46), ("player", "Pitcher", 160), ("next", "", 72), ("ovr", "OVR", 44),
                       ("stamina", "Stamina", 62), ("mood", "Mood", 46)):
        stree.heading(c_, text=t_)
        stree.column(c_, width=w_, stretch=False, anchor="w" if c_ == "player" else "center")
    stree.grid(row=1, column=1, rowspan=3, sticky="nsw", padx=(72, 0))
    sbar = ttk.Frame(lcols)
    sbar.grid(row=4, column=1, sticky="we", pady=(8, 0), padx=(72, 0))
    snextb = ttk.Button(sbar, text="Set as next starter", state="disabled")
    snextb.pack(side="left")
    sswapb = ttk.Button(sbar, text="Swap roles \u25be")
    sswapb.pack(side="left", padx=(6, 0))
    ssave = ttk.Button(sbar, text="Save pitching staff", state="disabled")
    ssave.pack(side="right")
    PTEXT = "Starting Pitcher"
    NEXT = "Starts next"
    lst_ = dict(keys=[], names={}, order=[], bench=[], staff=[], next=None)

    def lrender():
        for t_ in (ltree, btree, stree):
            t_.delete(*t_.get_children())
        mood = lst_.get("mood") or {}
        ovr = lst_.get("ovr") or {}
        energy = lst_.get("energy") or {}
        stam = lst_.get("stamina") or {}
        for i, (k, pos) in enumerate(lst_["order"]):
            ltree.insert("", "end", iid=str(i), values=(i + 1, PTEXT if pos == "P" else lst_["names"].get(k, "?"), pos,
                                                         "" if pos == "P" else ovr.get(k, ""),
                                                         "" if pos == "P" else energy.get(k, ""),
                                                         "" if pos == "P" else mood.get(k, "")))
        for i, k in enumerate(lst_["bench"]):
            btree.insert("", "end", iid=str(i), values=(lst_["names"].get(k, "?"), lst_["pos"].get(k, ""),
                                                         ovr.get(k, ""), energy.get(k, ""), mood.get(k, "")))
        for i, (role, k) in enumerate(lst_["staff"]):
            stree.insert("", "end", iid=str(i), values=(role, lst_["names"].get(k, "?") if k else "(open)",
                                                         NEXT if k and role.startswith("SP") and k == lst_["next"]
                                                         else "", ovr.get(k, "") if k else "",
                                                         stam.get(k, "") if k else "", mood.get(k, "") if k else ""))
        snextb.configure(state="disabled")

    def lfill(*_, keep=None):
        """the club's lineup and staff read from the save; keep: "staff" or "lineup", that part's unsaved changes
        kept (saving one, or picking another lineup, doesn't undo the other)"""
        old = {q: lst_.get(q) for q in ("order", "bench", "staff", "next", "club")}
        names = xclubs()
        lclub_box.configure(values=abc(names))
        mine = first_club("lineups")  # (your club, the first time a save is opened here)
        if mine in names:
            lclub.set(mine)
        if lclub.get() not in names and names:
            lclub.set(names[0])
        if lclub.get() not in names:
            return
        try:
            e = editor()
            club = names.index(lclub.get())
            L = e.lineups(club)
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        keys = [k for k in L["keys"] if k and k != 0xFFFFFFFF]
        prim = {k: E.PRIMARY.get(e.positions(k)[0], "") for k in keys}
        pit = {k: e.positions(k)[0] in E.PITCHER for k in keys}
        which = E.LINEUPS.index(lwhich.get())
        order = [[k, pos] for k, pos in L["lineups"][which]]
        used = {k for k, _ in order}
        staff = []
        for role, cap in zip(E.ROLES, E.Editor.ROLE_CAPS):
            ks = L["roles"][role]
            staff += [[f"{role} {j + 1}" if role == "SP" else role, k] for j, k in enumerate(ks)]
            if role != "SP":  # (the room left: open spots a pitcher can be moved into, as the game shows them)
                staff += [[role, None] for _ in range(cap - len(ks))]
        placed = {k for _, k in staff if k}
        staff += [["—", k] for k in sorted((k for k in keys if pit[k] and k not in placed), key=e.name)]
        sp = L["roles"]["SP"]
        ovr_, energy_, stam_ = {}, {}, {}
        for k in keys:
            try:
                ovr_[k] = pfacts(e, k)[0]
                energy_[k] = e.energy(k)
            except Exception:
                pass
            if pit[k]:
                try:
                    pp = e.pitches(k)
                    stam_[k] = f"{pp['current']}/{pp['stamina']}"
                except Exception:
                    pass
        lst_.update(keys=keys, names={k: e.name(k) for k in keys}, pos=prim, pit=pit, club=club, which=which,
                    ovr=ovr_, energy=energy_, stamina=stam_,
                    order=order, bench=sorted((k for k in keys if not pit[k] and k not in used), key=e.name),
                    staff=staff, next=sp[L["next"]] if sp else None)
        try:  # (each player's happiness and the club's chemistry, as the game works them out)
            import news05 as N_
            ch = e.chemistry(club, *N_.playing_time_marks(root))
        except Exception:
            ch = None
        lst_["mood"] = ch[1] if ch else {}
        if ch:
            db_ = database()
            t_ = db_.franchises[club] if db_ and club < len(db_.franchises) else None
            mine = t_ is not None and e.save.get("user") is not None and \
                db_.org_of.get(t_, t_) == e.save.get("user")
            eff = (ch[0] - 50) / 50 * N_.chemistry_effect(root)
            lchem.configure(text=f"Team chemistry: about {ch[0]}" + (
                f" ({eff:+.1f}% to your club's ratings in its games)" if mine and N_.chemistry_effect(root) else ""))
        else:
            lchem.configure(text="")
        if keep and old["club"] == club:
            for q in (("staff", "next") if keep == "staff" else ("order", "bench")):
                lst_[q] = old[q]
        lrender()
        lsave.configure(state="normal")
        ssave.configure(state="normal")

    def lpositions():
        return list(E.LINE_POS[1:]) if lst_["which"] in (0, 2) else list(E.LINE_POS[1:9])

    def swap_bench(i, b):
        """the bench's b-th into the batting order's i-th spot, at his position; the one out goes to the bench"""
        k, pos = lst_["order"][i]
        if pos == "P":
            return say("That's the starting pitcher's spot: move it in the order, or swap a hitter in elsewhere.")
        new = lst_["bench"][b]
        lst_["order"][i][0] = new
        lst_["bench"][b] = k
        lst_["bench"].sort(key=lambda k_: lst_["names"].get(k_, ""))
        lrender()
        ltree.selection_set(str(i))

    def set_pos(i, q):
        """the i-th hitter to position q; whoever had it takes his"""
        j = next((j for j, (_, p) in enumerate(lst_["order"]) if p == q), None)
        if j is not None:
            lst_["order"][j][1] = lst_["order"][i][1]
        lst_["order"][i][1] = q
        lrender()
        ltree.selection_set(str(i))

    def staff_swap(i, j):
        """two pitchers trade roles (the next start goes with the spot: the new starter there starts next)"""
        S_ = lst_["staff"]
        for a_, b_ in ((i, j), (j, i)):  # (the rotation and the closer stay full: an open spot can't go there)
            if not S_[b_][1] and S_[a_][0].split()[0] in ("SP", "CP"):
                return say("The rotation takes five starters and one closer: swap him with a pitcher instead.")
            # (and every bullpen role keeps one pitcher, as the game's staffs always do)
            if not S_[b_][1] and S_[a_][1]:
                r_ = S_[a_][0].split()[0]
                if r_ in ("LR", "MR", "SU") and sum(1 for r2, k2 in S_ if r2.split()[0] == r_ and k2) <= 1:
                    return say(f"Each bullpen role keeps at least one pitcher: he's the only {r_}. Swap him with "
                               "a pitcher instead.")
        nxt = next((n for n, (r, k) in enumerate(S_) if r.startswith("SP") and k == lst_["next"]), None)
        S_[i][1], S_[j][1] = S_[j][1], S_[i][1]
        if nxt is not None:
            lst_["next"] = S_[nxt][1]
        lrender()
        stree.selection_set(str(j))

    # dragging: a row to another in the batting order moves him there; between the order and the bench, the two swap;
    # in the staff, the two pitchers swap roles
    drag = {}

    def under(ev):
        w = ev.widget.winfo_containing(ev.x_root, ev.y_root)
        if w not in (ltree, btree, stree):
            return None, ""
        return w, w.identify_row(ev.y_root - w.winfo_rooty())

    def dpress(ev):
        drag.clear()
        row = ev.widget.identify_row(ev.y)
        if row:
            drag.update(w=ev.widget, row=row)

    def dmotion(ev):
        if not drag:
            return
        drag["moved"] = True
        ev.widget.configure(cursor="fleur")
        w, row = under(ev)
        if w is not None and row and (w is drag["w"] or {w, drag["w"]} == {ltree, btree}):
            w.selection_set(row)

    def drelease(ev):
        ev.widget.configure(cursor="")
        if not drag.pop("moved", False):
            return drag.clear()
        src_w, src = drag.pop("w"), int(drag.pop("row"))
        w, row = under(ev)
        if w is None or not row:
            return
        dst = int(row)
        if src_w is ltree and w is ltree and src != dst:
            r_ = lst_["order"].pop(src)
            lst_["order"].insert(dst, r_)
            lrender()
            ltree.selection_set(str(dst))
        elif src_w is btree and w is ltree:
            swap_bench(dst, src)
        elif src_w is ltree and w is btree:
            swap_bench(src, dst)
        elif src_w is stree and w is stree and src != dst:
            staff_swap(src, dst)

    for t_ in (ltree, btree, stree):
        t_.bind("<ButtonPress-1>", dpress, add="+")
        t_.bind("<B1-Motion>", dmotion, add="+")
        t_.bind("<ButtonRelease-1>", drelease, add="+")

    def popup(tree, ev, build):
        row = tree.identify_row(ev.y)
        if not row:
            return
        tree.selection_set(row)
        m = tk.Menu(tree, tearoff=0)
        build(m, int(row))
        if m.index("end") is None:
            return
        try:
            m.tk_popup(ev.x_root, ev.y_root)
        finally:
            m.grab_release()

    def pos_items(pm, i):
        k, pos = lst_["order"][i]
        if pos == "P":
            return
        for q in lpositions():
            if q != pos:
                who = next((lst_["names"].get(k_, "") for k_, p in lst_["order"] if p == q), "")
                pm.add_command(label=f"{q}" + (f"  (swap with {who})" if who else ""),
                               command=lambda q=q: set_pos(i, q))

    def bench_items(bm, i):
        if lst_["order"][i][1] == "P":
            return
        for b, k_ in enumerate(lst_["bench"]):
            bm.add_command(label=f"{lst_['names'].get(k_, '?')} ({lst_['pos'].get(k_, '')})",
                           command=lambda b=b: swap_bench(i, b))

    def staff_items(sm, i):
        for j, (r_, k_) in enumerate(lst_["staff"]):
            if j != i and (k_ or lst_["staff"][i][1]):
                sm.add_command(label=f"{lst_['names'].get(k_, '?') if k_ else '(open)'} ({r_})",
                               command=lambda j=j: staff_swap(i, j))

    def lmenu(m, i):
        if lst_["order"][i][1] == "P":
            return
        m.add_command(label="Player card...", command=lambda: player_card(lst_["order"][i][0]))
        pm = tk.Menu(m, tearoff=0)
        pos_items(pm, i)
        m.add_cascade(label="Position", menu=pm)
        if lst_["bench"]:
            bm = tk.Menu(m, tearoff=0)
            bench_items(bm, i)
            m.add_cascade(label="Swap in from the bench", menu=bm)

    def post_under(btn, tree, items, what):
        """the same choices as the right-click menu, under a button, for the row picked in tree"""
        sel = tree.selection()
        if not sel:
            return say(f"Pick {what} first.", "#a33")
        m = tk.Menu(btn, tearoff=0)
        items(m, int(sel[0]))
        if m.index("end") is None:
            return say("Nothing to choose for that one.", "#a33")
        try:
            m.tk_popup(btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height())
        finally:
            m.grab_release()

    def set_next():
        sel = stree.selection()
        if not sel:
            return
        i = int(sel[0])
        role, k = lst_["staff"][i]
        if k and role.startswith("SP") and k != lst_["next"]:
            lst_.update(next=k)
            lrender()
            stree.selection_set(str(i))
            snext_state()

    def snext_state(*_):
        sel = stree.selection()
        ok = False
        if sel:
            role, k = lst_["staff"][int(sel[0])]
            ok = bool(k) and role.startswith("SP") and k != lst_["next"]
        snextb.configure(state="normal" if ok else "disabled")

    lposb.configure(command=lambda: post_under(lposb, ltree, pos_items, "a hitter in the batting order"))
    lbenchb.configure(command=lambda: post_under(lbenchb, ltree, bench_items, "a hitter in the batting order"))
    sswapb.configure(command=lambda: post_under(sswapb, stree, staff_items, "a pitcher"))
    snextb.configure(command=set_next)
    stree.bind("<<TreeviewSelect>>", snext_state, add="+")

    def bmenu(m, b):
        m.add_command(label="Player card...", command=lambda: player_card(lst_["bench"][b]))
        hm = tk.Menu(m, tearoff=0)
        for i, (k, pos) in enumerate(lst_["order"]):
            if pos != "P":
                hm.add_command(label=f"{lst_['names'].get(k, '?')} ({pos})", command=lambda i=i: swap_bench(i, b))
        m.add_cascade(label="Swap into the lineup for", menu=hm)

    def smenu(m, i):
        role, k = lst_["staff"][i]
        if k:
            m.add_command(label="Player card...", command=lambda: player_card(k))
        if k and role.startswith("SP") and k != lst_["next"]:
            m.add_command(label="Set as next starter", command=set_next)
        sm = tk.Menu(m, tearoff=0)
        staff_items(sm, i)
        m.add_cascade(label="Swap roles with", menu=sm)

    ltree.bind("<Button-3>", lambda ev: popup(ltree, ev, lmenu))
    btree.bind("<Button-3>", lambda ev: popup(btree, ev, bmenu))
    stree.bind("<Button-3>", lambda ev: popup(stree, ev, smenu))

    def lsave_go():
        try:
            e = editor()
            e.set_lineup(lst_["club"], lst_["which"], [(None if p == "P" else k, p) for k, p in lst_["order"]])
            e.write(root, "Save Editor - lineup")
        except Exception as ex:
            return say(f"Nothing was changed: {ex}.", "#a33")
        load_saves()
        lfill(keep="staff")
        say(f"Saved the {lclub.get()}' lineup {lwhich.get()}. The old save is in Saves > Backups.", "#1a7f37")

    def ssave_go():
        roles = {r_: [] for r_ in E.ROLES}
        for role, k in lst_["staff"]:
            if role != "\u2014" and k:
                roles[role.split()[0]].append(k)
        try:
            e = editor()
            e.set_roles(lst_["club"], roles)
            if lst_["next"] in roles["SP"]:
                e.set_next_starter(lst_["club"], roles["SP"].index(lst_["next"]))
            e.write(root, "Save Editor - pitching staff")
        except Exception as ex:
            return say(f"Nothing was changed: {ex}.", "#a33")
        load_saves()
        lfill(keep="lineup")
        say(f"Saved the {lclub.get()}' pitching staff. The old save is in Saves > Backups.", "#1a7f37")

    ttk.Label(lf, foreground="#666", wraplength=600, justify="left", text=(
        "Drag players to move them, or pick one and use the buttons. Mood is happiness out of 100. "
        "The game may change CPU clubs' lineups.")).grid(
        row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
    lsave.configure(command=lsave_go)
    ssave.configure(command=ssave_go)
    lclub_box.bind("<<ComboboxSelected>>", lfill)
    lwhich_box.bind("<<ComboboxSelected>>", lambda _: lfill(keep="staff"))
    book.bind("<<NotebookTabChanged>>", lambda _: book.select() == str(lf) and lfill(), add="+")

    # ---- free agents ---------------------------------------------------------------------------------------------
    # (a free agent signed into the roster slot of a player the club lets go, a hitter for a hitter and a pitcher for
    # a pitcher; in a dynasty with a contract, and into the game's log of moves, so League News has the signing)
    ff = ttk.Frame(book, padding=10)
    book.add(ff, text="Transactions")  # (the game's names: its Transactions menu)
    ff.columnconfigure(1, weight=1)
    fq = tk.StringVar()
    fmode = tk.StringVar(value="sign")
    fmodes = ttk.Frame(ff)
    fmodes.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
    for v_, t_ in (("sign", "Sign Free Agents"), ("up", "Call Ups/Send Downs")):
        ttk.Radiobutton(fmodes, text=t_, value=v_, variable=fmode, command=lambda: ffill()).pack(side="left",
                                                                                              padx=(0, 14))
    fline = ttk.Frame(ff)
    fline.grid(row=0, column=0, columnspan=2, sticky="w")
    fline.grid_configure(row=1)
    flabel = ttk.Label(fline, text="Free agent")
    flabel.pack(side="left")
    fent = ttk.Entry(fline, textvariable=fq, width=20)
    fent.pack(side="left", padx=(10, 6))
    ttk.Button(fline, text="Find", command=lambda: ffill()).pack(side="left")
    ttk.Label(fline, text="(blank: all)", foreground="#666").pack(side="left", padx=6)
    fcols = ttk.Frame(ff)
    fcols.grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))
    fpt = ptable(fcols, height=16, level=True, on_select=lambda: frel_fill())
    flist = fpt["tree"]
    flist.grid(row=0, column=0, sticky="nw")
    fright = ttk.Frame(fcols)
    fright.grid(row=0, column=1, sticky="nw", padx=(16, 0))
    fclub = tk.StringVar()
    fwith = ttk.Label(fright, text="Signs with")
    fwith.grid(row=0, column=0, sticky="w")
    fclub_box = ttk.Combobox(fright, textvariable=fclub, state="readonly", width=20)
    fclub_box.grid(row=0, column=1, sticky="w", padx=(8, 0))
    flets = ttk.Label(fright, text="Lets go")
    flets.grid(row=1, column=0, sticky="nw", pady=(6, 0))
    rpt = ptable(fright, height=10,
                 on_select=lambda: fgo.configure(state="normal" if rpt["tree"].selection() else "disabled"))
    frel = rpt["tree"]
    frel.grid(row=1, column=1, sticky="w", padx=(8, 0), pady=(6, 0))
    fpay_row = ttk.Frame(fright)
    fpay_row.grid(row=2, column=1, sticky="w", padx=(8, 0), pady=(6, 0))
    fpay_l = ttk.Label(fright, text="Contract")
    fpay_l.grid(row=2, column=0, sticky="w", pady=(6, 0))
    fpay, fyears = tk.StringVar(value="0.5"), tk.StringVar(value="1")
    ttk.Spinbox(fpay_row, textvariable=fpay, from_=0.1, to=25.6, increment=0.1, width=6).pack(side="left")
    ttk.Label(fpay_row, text="$M a year,").pack(side="left", padx=(4, 8))
    ttk.Spinbox(fpay_row, textvariable=fyears, from_=1, to=E.MAX_YEARS, width=3).pack(side="left")
    ttk.Label(fpay_row, text="years").pack(side="left", padx=4)
    fbar = ttk.Frame(ff)
    fbar.grid(row=3, column=0, columnspan=2, sticky="we", pady=(8, 0))
    ttk.Label(fbar, foreground="#666", text="Click a column to sort; double-click a player for his card.").pack(
        side="left")
    fgo = ttk.Button(fright, text="Sign", state="disabled")  # (under the contract; Call up in that mode)
    fgo.grid(row=3, column=1, sticky="w", padx=(8, 0), pady=(10, 0))
    fst = dict(fas=[], rel=[])

    def fpos(e, k):
        return E.PRIMARY.get(e.positions(k)[0], "")

    def ffill(*_):
        flist.delete(*flist.get_children())
        frel.delete(*frel.get_children())
        fst["fas"], fst["rel"] = [], []
        fgo.configure(state="disabled")
        try:
            e = editor()
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        up = fmode.get() == "up"
        for w_ in (fpay_l, fpay_row):
            w_.grid() if not e.rosters and not up else w_.grid_remove()
        flabel.configure(text="Farm player" if up else "Free agent")
        fwith.configure(text="Club" if up else "Signs with")
        flets.configure(text="Sends down" if up else "Lets go")
        fgo.configure(text="Call up" if up else "Sign")
        say("")
        names = xclubs()
        fclub_box.configure(values=abc(names))
        mine = first_club("transactions")  # (your club, the first time a save is opened here)
        if mine in names:
            fclub.set(mine)
        if fclub.get() not in names and names:
            fclub.set(names[0])
        t = fq.get().strip().lower()
        if up:  # (the club's farm teams' players, with their level)
            db_ = database()
            if not db_ or fclub.get() not in names:
                return
            try:
                farm = e.farm(names.index(fclub.get()), db_)
            except Exception as ex:
                return say(f"Can't read that save: {ex}", "#a33")
            teams = e.team_keys()
            rows = [(k, db_.levels.get(teams[i], "")) for i in farm for k in e.roster(i) if k and k != 0xFFFFFFFF]
            rows = [(k, lv) for k, lv in rows if t in e.name(k).lower()]
            fst["fas"] = [k for k, _ in rows]
            pset(fpt, e, fst["fas"], levels=dict(rows))
            return say("" if rows else "No farm players by that name for this club.")
        fst["fas"] = [k for k in e.free_agents() if t in e.name(k).lower()]
        pset(fpt, e, fst["fas"], levels={k: "FA" for k in fst["fas"]})
        say("" if fst["fas"] else "No free agents by that name in this save.")

    def frel_fill(*_):
        frel.delete(*frel.get_children())
        fst["rel"] = []
        fgo.configure(state="disabled")
        if not flist.selection() or fclub.get() not in xclubs():
            return
        try:
            e = editor()
            k = int(flist.selection()[0])
            pit = e.positions(k)[0] in E.PITCHER
            r = [k_ for k_ in e.roster(xclubs().index(fclub.get())) if k_ and (e.positions(k_)[0] in E.PITCHER) == pit]
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        fst["rel"] = r
        pset(rpt, e, r)

    def fsign():
        if not flist.selection() or not frel.selection():
            return say("Pick a player, and the one he takes the place of.", "#a33")
        if fmode.get() == "up":
            try:
                e = editor()
                e.call_up(xclubs().index(fclub.get()), int(flist.selection()[0]), int(frel.selection()[0]),
                          database())
                e.write(root, "Save Editor - call-up")
            except Exception as ex:
                return say(f"Nothing was changed: {ex}.", "#a33")
            load_saves()
            ffill()
            return say(f"{e.changed[-1]}. The old save is in Saves > Backups.", "#1a7f37")
        try:
            e = editor()
            k = int(flist.selection()[0])
            rel = int(frel.selection()[0])
            pay = years = None
            if not e.rosters:
                try:
                    pay = round(float(fpay.get()) * 1_000_000)
                except ValueError:
                    return say("Nothing was changed: the pay is in millions a year, like 0.5.", "#a33")
                years = number(fyears, "Years", E.MAX_YEARS)
            e.sign(k, xclubs().index(fclub.get()), rel, pay, years, database().franchises if database() else None)
            e.write(root, "Save Editor - free agent signed")
        except Exception as ex:
            return say(f"Nothing was changed: {ex}.", "#a33")
        load_saves()
        ffill()
        say(f"{e.changed[-1]}. The old save is in Saves > Backups.", "#1a7f37")

    fclub_box.bind("<<ComboboxSelected>>", lambda _: ffill() if fmode.get() == "up" else frel_fill())
    fent.bind("<Return>", ffill)
    fgo.configure(command=fsign)
    book.bind("<<NotebookTabChanged>>", lambda _: book.select() == str(ff) and ffill(), add="+")

    # ---- retired players ---------------------------------------------------------------------------------------
    rf = ttk.Frame(book, padding=10)
    book.add(rf, text="Retired Players")
    rf.columnconfigure(1, weight=1)
    ttk.Label(rf, foreground="#666", wraplength=540, justify="left", text=(
        "Restore a retired player as a free agent, as an earlier copy of this save had him. He replaces one of "
        "the weakest unsigned free agents.")).grid(
        row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
    ttk.Label(rf, text="From").grid(row=1, column=0, sticky="w")
    fline = ttk.Frame(rf)
    fline.grid(row=1, column=1, sticky="w", padx=(10, 0))
    frombox = ttk.Combobox(fline, state="readonly", width=46)
    frombox.pack(side="left")
    fbrowse = ttk.Button(fline, text="Browse...")
    fbrowse.pack(side="left", padx=6)
    ttk.Label(rf, text="Player").grid(row=2, column=0, sticky="w", pady=(6, 0))
    rline = ttk.Frame(rf)
    rline.grid(row=2, column=1, sticky="w", padx=(10, 0), pady=(6, 0))
    rq = tk.StringVar()
    rent = ttk.Entry(rline, textvariable=rq, width=24)
    rent.pack(side="left")
    rfind = ttk.Button(rline, text="Find")
    rfind.pack(side="left", padx=6)
    rlist = tk.Listbox(rf, height=6, width=44, exportselection=False)
    rlist.grid(row=3, column=1, sticky="w", padx=(10, 0), pady=4)
    rbar = ttk.Frame(rf)
    rbar.grid(row=4, column=0, columnspan=2, sticky="we", pady=(8, 0))
    rgo = ttk.Button(rbar, text="Restore Player", state="disabled")
    rgo.pack(side="left")
    sources = []

    def load_sources(keep=False):
        """the copies to restore from; keep: the same save again (one more backup of it now), the copy picked kept"""
        was = sources[frombox.current()] if keep and sources and frombox.current() >= 0 else None
        sources[:] = E.earlier_copies(root, saves[box.current()]["folder"]) if saves and box.current() >= 0 else []
        frombox.configure(values=[lb for lb, _ in sources])
        if was and was[1] not in [f_ for _, f_ in sources]:  # (one from Browse...)
            sources.append(was)
            frombox.configure(values=[lb for lb, _ in sources])
        if was:
            frombox.current([f_ for _, f_ in sources].index(was[1]))
            return
        if sources:
            frombox.current(0)
        else:
            frombox.set("(no backups of this save yet: Browse... for an earlier copy)")
        rlist.delete(0, "end")
        rgo.configure(state="disabled")

    def browse():
        f = filedialog.askopenfilename(title="An earlier copy of this dynasty (its data.dat)",
                                       filetypes=[("Xbox save", "data.dat"), ("All files", "*.*")])
        if f:
            sources.append((f"{os.path.basename(os.path.dirname(f))} (chosen)", os.path.dirname(f)))
            frombox.configure(values=[lb for lb, _ in sources])
            frombox.current(len(sources) - 1)

    def rfind_go(*_):
        rlist.delete(0, "end")
        st["retired"] = []
        rgo.configure(state="disabled")
        if frombox.current() < 0 or not sources:
            return say("Pick the earlier copy to restore him from.", "#a33")
        try:
            e, old = editor(), E.open_save(sources[frombox.current()][1])
        except Exception as ex:
            return say(f"Can't read that save: {ex}", "#a33")
        t = rq.get().lower().strip()
        st["retired"] = [(k, n) for k, n in e.retired(old) if t in n.lower()][:300]
        for k, n in st["retired"]:
            rlist.insert("end", n)
        say("" if st["retired"] else "No retired player by that name in that copy.")

    def rpick(*_):
        rgo.configure(state="normal" if rlist.curselection() else "disabled")

    def rgo_go():
        sel = rlist.curselection()
        if not sel:
            return
        k, n = st["retired"][sel[0]]
        try:
            e, old = editor(), E.open_save(sources[frombox.current()][1])
            _, gone = e.unretire(old, k)
            e.write(root, f"Save Editor - {n} brought back")
        except Exception as ex:
            return say(f"Nothing was changed: {ex}.", "#a33")
        load_saves()
        rfind_go()
        say(f"{n} is a free agent again (in place of {gone}, an unsigned free agent). The old save is in "
            "Saves > Backups.", "#1a7f37")

    fbrowse.configure(command=browse)
    rfind.configure(command=rfind_go)
    rent.bind("<Return>", rfind_go)
    rlist.bind("<<ListboxSelect>>", rpick)
    rgo.configure(command=rgo_go)

    # ---- the team and the season: payroll_tool, team_changer_tool, playoffs_tool and short_season_tool, on the save
    # picked above ---------------------------------------------------------------------------------------------------
    shared = lambda: saves[box.current()] if saves and box.current() >= 0 else None
    bf = ttk.Frame(book, padding=10)
    book.add(bf, text="Budget")
    budget_refresh = payroll_tool(bf, root, tk, ttk, shared=shared)
    tf = ttk.Frame(book, padding=10)
    book.add(tf, text="Team Changer")
    team_changer_refresh = team_changer_tool(tf, root, tk, ttk, shared=shared)
    yf = ttk.Frame(book, padding=10)
    book.add(yf, text="Playoffs Editor")
    playoffs_refresh = playoffs_tool(yf, root, tk, ttk, shared=shared)
    zf = ttk.Frame(book, padding=10)
    book.add(zf, text="Standings Projector")
    standings_refresh = short_season_tool(zf, root, tk, ttk, shared=shared)

    # ---- an owner mode's books (E.owner_books, the game's tables), read only ------------------------------------
    of = ttk.Frame(book, padding=10)
    book.add(of, text="Owner")
    of.columnconfigure(0, weight=1)
    ohead = ttk.Label(of, text="", wraplength=560, justify="left")
    ohead.grid(row=0, column=0, sticky="w")
    otree = ttk.Treeview(of, columns=("what", "now", "expected"), show="headings", height=14)
    for c_, t_, w_ in (("what", "", 250), ("now", "This season so far", 140), ("expected", "Expected", 120)):
        otree.heading(c_, text=t_)
        otree.column(c_, width=w_, anchor="w" if c_ == "what" else "e")
    otree.grid(row=1, column=0, sticky="we", pady=(8, 0))
    ttk.Label(of, foreground="#666", wraplength=560, justify="left", text=(
        "The owner's books, as the game keeps them. Change the bank balance in the Budget tab.")).grid(
        row=2, column=0, sticky="w", pady=(6, 0))
    money_ = lambda v: ("-" if v < 0 else "") + (f"${abs(v) / 1e6:,.2f}M" if abs(v) >= 1e5 else f"${abs(v):,.0f}")

    def ofill():
        otree.delete(*otree.get_children())
        try:
            b = editor().owner_books()
        except Exception as ex:
            return ohead.configure(text=f"Can't read that save: {ex}")
        if not b:
            return ohead.configure(text="Owner mode saves only.")
        g = b["games"]
        att = f", average attendance {sum(x['attendance'] for x in g) // len(g):,}" if g else ""
        ohead.configure(text=(
            f"Owner: {b['name']}. Bank balance {money_(b['bank'])} (started at {money_(b['start'])}). "
            f"{len(g)} home game{'s' if len(g) != 1 else ''} played{att}."
            + (f" Spring training: {len(b['spring'])} home games." if b["spring"] else "")))
        n = 0
        tot = [0.0, 0.0]
        for name, (now, exp) in b["revenue"].items():
            otree.insert("", "end", iid=f"r{n}", values=(name, money_(now), money_(exp) if exp else ""))
            n += 1
            tot[0] += now
            tot[1] += exp
            for it, v in b["items"].get(name, {}).items():
                otree.insert("", "end", iid=f"r{n}", values=("    " + it, money_(v), ""))
                n += 1
        otree.insert("", "end", iid=f"r{n}", values=("Total revenue", money_(tot[0]), money_(tot[1])))
        n += 1
        spent = [0.0, 0.0]
        for name, now, exp in b["expenses"]:
            otree.insert("", "end", iid=f"r{n}", values=(name, money_(now), money_(exp) if exp else ""))
            n += 1
            spent[0] += now
            spent[1] += exp
        otree.insert("", "end", iid=f"r{n}", values=("Total expenses", money_(spent[0]), money_(spent[1])))
        otree.insert("", "end", iid=f"r{n + 1}", values=("Net income", money_(tot[0] - spent[0]),
                                                         money_(tot[1] - spent[1])))
    book.bind("<<NotebookTabChanged>>", lambda _: book.select() == str(of) and ofill(), add="+")

    def team_refresh():
        if saves and box.current() >= 0 and saves[box.current()]["type"] == "Rosters":
            return  # (its season's tabs are hidden: a roster save has none)
        for f in (budget_refresh, team_changer_refresh, playoffs_refresh, standings_refresh):
            if f:
                f()

    def kind_tabs():
        """a roster save has players and rosters, no season: its dynasty-only tabs hidden"""
        rost = bool(saves) and box.current() >= 0 and saves[box.current()]["type"] == "Rosters"
        own = bool(saves) and box.current() >= 0 and saves[box.current()]["type"] == "Owner Mode"
        for f_ in (rf, bf, tf, yf, zf):
            book.tab(f_, state="hidden" if rost else "normal")
        book.tab(of, state="normal" if own else "hidden")
        if (rost and book.select() in [str(f_) for f_ in (rf, bf, tf, yf, zf)]) or (not own and book.select() == str(of)):
            book.select(plf)

    def load_saves():
        st["shown"] = {pbook.select()}  # (after a save: the other player tabs read again when opened)
        # (the save picked is kept by its folder: its label has its time, which each change moves on, and two saves can
        # have the same one)
        old = saves[box.current()]["folder"] if saves and box.current() >= 0 else None
        saves[:] = [s for s in S.list_saves(root) if s["type"] in ("Dynasty", "Owner Mode", "Rosters")]
        kind_ = {"Rosters": "Rosters, ", "Owner Mode": "Owner mode, "}
        labels = [f"{s['name']} ({kind_.get(s['type'], '')}{when_text(s['when'])})" for s in saves]
        box.configure(values=labels)
        folders = [s["folder"] for s in saves]
        if old in folders:
            box.current(folders.index(old))
        elif labels:
            box.current(0)
        else:
            box.set("(no dynasty, owner mode or roster saves yet: start one and save it)")
        load_sources(keep=old in folders)
        if old and old not in folders:  # (the save is gone: nothing found in it stays picked)
            slist.delete(0, "end")
            scleared()
        kind_tabs()
        team_refresh()

    box.bind("<<ComboboxSelected>>", lambda _: (say(""), load_sources(), slist.delete(0, "end"), scleared(),
        kind_tabs(), team_refresh(), book.select() == str(xf) and xload(), book.select() == str(ff) and ffill(),
        book.select() == str(lf) and lfill()))
    return lambda: (say(""), load_saves())


def short_season_tool(frm, root, tk, ttk, shared=None):
    """Standings Projector: every MLB team's record projected to 162 games, in the running game or in a dynasty save.
    The game's Tools menu (F10) does the first in the game. Short seasons end on their own now (hooks.cpp). The Save
    Editor's Standings Projector tab; shared: its chosen save ({folder, type}) or None."""
    import saves05 as S
    import settings as ST
    from tkinter import messagebox

    if shared is None:
        ttk.Label(frm, text="Standings Projector", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=3,
                                                                                        sticky="w")
    ttk.Label(frm, foreground="#666", wraplength=560, justify="left", text=(
        "Projects every team's record to 162 games at its winning percentage, for a dynasty stuck at the end of a "
        "short season from an older MVP05-Plus. Also in the game: F10 (or Back + Start).")).grid(
        row=1, column=0, columnspan=3, sticky="w", pady=(0, 8))
    how = tk.StringVar(value="game" if shared is None else "save")
    ttk.Radiobutton(frm, variable=how, value="game", text=(
        "In the running game (save the dynasty after the last regular season game, stay on that screen)")).grid(
        row=2 if shared is None else 3, column=0, columnspan=3, sticky="w")
    ttk.Radiobutton(frm, variable=how, value="save", text=(
        "In a saved dynasty, with the game closed:" if shared is None else
        "In the save picked above, with the game closed")).grid(
        row=3 if shared is None else 2, column=0, columnspan=1 if shared is None else 3, sticky="w")
    save_box = ttk.Combobox(frm, state="readonly", width=34)
    if shared is None:
        save_box.grid(row=3, column=1, columnspan=2, sticky="w", padx=(6, 0))
    row = ttk.Frame(frm)
    row.grid(row=4, column=0, columnspan=3, sticky="w", pady=6)
    ttk.Label(row, text="Games in the season:").pack(side="left")
    games = tk.StringVar(value=str(ST.read(root).get("season_games", 162)))
    ttk.Spinbox(row, textvariable=games, from_=1, to=162, width=6).pack(side="left", padx=6)
    ttk.Label(row, foreground="#666", text="(starts as your Schedule tab's; a saved dynasty's is read from it)").pack(
        side="left")
    tree = ttk.Treeview(frm, columns=("t", "now", "full"), show="headings", height=8)
    for c, t, wd in (("t", "Team", 90), ("now", "Now", 110), ("full", "162 games", 110)):
        tree.heading(c, text=t)
        tree.column(c, width=wd, anchor="center")
    tree.grid(row=5, column=0, columnspan=3, sticky="w", pady=(4, 0))
    tree.grid_remove()  # shown once there are standings to show
    note = ttk.Label(frm, wraplength=560, justify="left")
    note.grid(row=6, column=0, columnspan=3, sticky="w", pady=4)
    buttons = ttk.Frame(frm)
    buttons.grid(row=7, column=0, columnspan=3, sticky="w")
    find_b = ttk.Button(buttons, text="Find the standings")
    write_b = ttk.Button(buttons, text="Write them, 162 games long", state="disabled")
    find_b.pack(side="left")
    write_b.pack(side="left", padx=6)
    state, saves = {}, []

    def say(text, colour="#555"):
        frm.after(0, lambda: note.configure(text=text, foreground=colour))

    def load_saves(*_):
        if shared is not None:
            return
        saves[:] = [s for s in S.list_saves(root) if s["type"] in ("Dynasty", "Owner Mode")]
        save_box.configure(values=[f"{s['name']} ({when_text(s['when'])})" for s in saves])
        if saves and save_box.current() < 0:
            save_box.current(0)
        if not saves:
            save_box.set("(no dynasty saves yet)")
    load_saves()

    def forget():
        if state.get("kind") == "game":
            import standings_mem as M
            M.close(state["h"])
        state.clear()
        write_b.configure(state="disabled")

    def show(records):
        tree.delete(*tree.get_children())
        if records:
            tree.grid()
        else:
            tree.grid_remove()
        for t, wn, ls in records:
            pw, pl = S.project(wn, ls)
            tree.insert("", "end", values=(t, f"{wn}-{ls}", f"{pw}-{pl}"))

    def season_games():
        try:
            n = int(games.get())
        except ValueError:
            n = 0
        if not 1 <= n <= 162:
            messagebox.showinfo("Standings Projector", "Enter how many games the season has (1 to 162).", parent=frm)
            return None
        return n

    def find():
        forget()
        if how.get() == "save":
            s = shared() if shared is not None else saves[save_box.current()] if saves and save_box.current() >= 0 else None
            if s is None:
                return say("No dynasty save to choose: save one in the game first.", "#a33")
            try:
                r = S.read_standings(s["folder"])
            except Exception as e:
                show([])
                return say(f"Stopped: {e}", "#a33")
            if r["season"]:
                games.set(str(r["season"]))
            left = r["scheduled"] - r["played"] if r["scheduled"] else None
            show(r["records"])
            if left:
                say(f"{r['name']}: {left} of the season's games aren't played yet. Write this after the last one.",
                    "#a33")
            else:
                say(f"{r['name']}" + (f": a {r['season']}-game season, all played." if r["season"] else ".") +
                    " Check the records, then write them.")
            state.update(kind="save", save=s)
            write_b.configure(state="normal")
            return
        n = season_games()
        if not n:
            return
        find_b.configure(state="disabled")
        say(f"Looking for {n}-game standings in the running game...")

        def work():
            import standings_mem as M
            try:
                h, addr, fmt, recs = M.find(n, root, lambda t: say(t))
            except Exception as e:
                frm.after(0, lambda: (show([]), find_b.configure(state="normal")))
                return say(f"Stopped: {e}", "#a33")

            def done():
                state.update(kind="game", h=h, addr=addr, fmt=fmt, n=n)
                show([(t, a, b) for t, (a, b) in zip(S.MLB_TEAMS, recs)])
                say("Found in the running game. Check the records, then write them.")
                find_b.configure(state="normal")
                write_b.configure(state="normal")
            frm.after(0, done)
        threading.Thread(target=work, daemon=True).start()

    def write():
        kind = state.get("kind")
        try:
            if kind == "save":
                S.patch_standings(root, state["save"]["folder"], say=lambda t: say(t, "#1a7f37"))
                load_saves()
            elif kind == "game":
                import standings_mem as M
                ok = M.apply(state["h"], state["addr"], state["fmt"], state["n"])
                state.clear()
                say("Written. In the game: advance to the playoffs, then save the dynasty." if ok else
                    "Couldn't write to the game's memory: try opening the Launcher as administrator.",
                    "#1a7f37" if ok else "#a33")
        except Exception as e:
            say(f"Stopped: {e}", "#a33")
        forget()

    find_b.configure(command=find)
    write_b.configure(command=write)
    how.trace_add("write", lambda *_: (forget(), show([]), say("")))
    def opened():  # each time the tool is opened: the dynasty list, and the schedule's length as it is now
        games.set(str(ST.read(root).get("season_games", 162)))
        load_saves()
        if shared is not None:  # (another save picked, or this one changed)
            forget()
            show([])
            say("")
    return opened


def updates_section(frm, root, tk, ttk, row):
    """Settings tab: this version, Check for updates, the check at start, and undoing the last update."""
    import updater
    ttk.Label(frm, text="Updates", font=("Segoe UI", 10, "bold")).grid(row=row, column=0, columnspan=3, sticky="w",
                                                                      pady=(0, 4))
    line = ttk.Frame(frm)
    line.grid(row=row + 1, column=0, columnspan=3, sticky="w")
    status = ttk.Label(frm, foreground="#555", wraplength=260, justify="left")
    status.grid(row=row + 3, column=0, columnspan=3, sticky="w", pady=(4, 0))
    auto = tk.BooleanVar(value=launcher_option(root, "check_updates", True))
    ttk.Label(line, text=f"This is {VERSION}.").pack(side="left")
    ttk.Button(line, text="Check now",
               command=lambda: check_for_update(frm.winfo_toplevel(), root, tk, ttk, status=status)).pack(
        side="left", padx=(12, 0))
    ttk.Checkbutton(frm, text="Check when the Launcher opens", variable=auto,
                    command=lambda: set_launcher_option(root, "check_updates", auto.get())).grid(
        row=row + 2, column=0, columnspan=3, sticky="w", pady=(4, 0))
    last = updater.last_update(root)
    if last:
        def do_undo():
            from tkinter import messagebox
            if not messagebox.askyesno("Undo the update", f"Go back to {GAME} {last['from']}?\n\n"
                                       "Your game files, saves and settings stay as they are.", parent=frm):
                return
            try:
                back = updater.undo(root)
            except updater.UpdateError as e:
                status.configure(text=f"Couldn't undo it: {e}", foreground="#a33")
                return
            messagebox.showinfo("Undo the update", f"Back to {GAME} {back}. The Launcher restarts now.", parent=frm)
            updater.restart(pretend=back)
            frm.winfo_toplevel().destroy()
        ttk.Button(line, text=f"Back to {last['from']}", command=do_undo).pack(side="left", padx=(6, 0))


def check_for_update(w, root, tk, ttk, quiet=False, status=None):
    """Asks GitHub in the background; a newer release opens the update window. quiet: say nothing otherwise."""
    import updater

    def say(text, colour="#555"):
        if status is not None:
            w.after(0, lambda: status.configure(text=text, foreground=colour))

    def work():
        try:
            info = updater.check(VERSION)
        except updater.UpdateError as e:
            if not quiet:
                say(f"Couldn't check: {e}", "#a33")
            return
        if info:
            say(f"{GAME} {info['version']} is out.", "#1a7f37")
            w.after(0, lambda: update_window(w, root, tk, ttk, info))
        elif not quiet:
            say(f"{VERSION} is the latest.", "#1a7f37")

    say("Checking...")
    threading.Thread(target=work, daemon=True).start()


def update_window(w, root, tk, ttk, info):
    """What's new in the release, and Update now: download, check, install, restart."""
    import updater
    import webbrowser
    win = tk.Toplevel(w)
    win.title(f"{GAME} {info['version']}")
    win.transient(w)
    win.resizable(False, False)
    f = ttk.Frame(win, padding=14)
    f.grid()
    ttk.Label(f, text=f"{GAME} {info['version']} is out", font=("Segoe UI", 12, "bold")).grid(row=0, column=0,
                                                                                           columnspan=3, sticky="w")
    ttk.Label(f, foreground="#555", text=f"You have {VERSION}. Your game files, saves, backups, button art and "
              "settings stay as they are.", wraplength=520, justify="left").grid(row=1, column=0, columnspan=3,
                                                                                sticky="w", pady=(2, 8))
    notes = tk.Text(f, width=72, height=14, wrap="word", relief="solid", borderwidth=1, font=("Segoe UI", 9))
    import re
    text = "\n".join(re.sub(r"^\s*[-*] ", "\u2022 ", re.sub(r"^#+\s*", "", line)).replace("**", "")
                     for line in info["notes"].strip().splitlines())
    notes.insert("1.0", text or "(no notes)")
    notes.configure(state="disabled")
    notes.grid(row=2, column=0, columnspan=3, sticky="we")
    bar = ttk.Progressbar(f, length=520, mode="determinate", maximum=1.0)
    bar.grid(row=3, column=0, columnspan=3, sticky="we", pady=(10, 2))
    note = ttk.Label(f, foreground="#555", wraplength=520, justify="left")
    note.grid(row=4, column=0, columnspan=3, sticky="w")
    buttons = ttk.Frame(f)
    buttons.grid(row=5, column=0, columnspan=3, sticky="e", pady=(10, 0))
    go = ttk.Button(buttons, text="Update now")
    later = ttk.Button(buttons, text="Later", command=win.destroy)
    ttk.Button(buttons, text="See it on GitHub", command=lambda: webbrowser.open(info["page"])).pack(side="left")
    later.pack(side="right")
    go.pack(side="right", padx=6)

    def say(text, colour="#555"):
        win.after(0, lambda: note.configure(text=text, foreground=colour))

    def work():
        try:
            mb = info["size"] / 2**20 if info.get("size") else 0
            say(f"Downloading {info['name']}" + (f" ({mb:.0f} MB)..." if mb else "..."))
            z = updater.download(root, info, lambda d, t: win.after(0, lambda: bar.configure(
                value=min(d / t, 1.0) * 0.9 if t else 0)))
            say("Checking the download...")
            files = updater.verify(z)
            say("Installing...")
            updater.apply(root, files, VERSION)
            win.after(0, lambda: bar.configure(value=1.0))
        except Exception as e:  # (UpdateError mostly)
            say(f"Not updated: {e}", "#a33")
            win.after(0, lambda: (go.configure(state="normal"), later.configure(state="normal")))
            return
        say(f"Updated to {info['version']}. The Launcher restarts now.", "#1a7f37")
        win.after(1500, lambda: (updater.restart(), w.destroy()))

    def start():
        if updater.game_running():
            note.configure(text="MVP05 is running: quit the game first, then Update now.", foreground="#a33")
            return
        go.configure(state="disabled")
        later.configure(state="disabled")
        threading.Thread(target=work, daemon=True).start()
    go.configure(command=start)
    # (not closed while it's updating: the new Launcher has to start afterwards)
    win.protocol("WM_DELETE_WINDOW", lambda: None if str(later.cget("state")) == "disabled" else win.destroy())

    win.withdraw()  # (shown once it's placed: in the screen's middle)
    centre(win)
    win.deiconify()


def backups_tab(frm, root, tk, ttk, refresh_current):
    from tkinter import messagebox
    import backups as B
    import settings as ST

    ttk.Label(frm, wraplength=520, justify="left", text=(
        "The game makes a backup each time it starts. Open a date to restore or compare a save, or click the date to "
        "restore every save from it.")).grid(
        row=1, column=0, sticky="w", pady=(0, 8))
    tree = ttk.Treeview(frm, columns=("state",), show="tree headings", height=10, selectmode="extended")
    tree.heading("#0", text="Backed up / save")
    tree.heading("state", text="Compared to current saves")
    tree.column("#0", width=370, anchor="w")
    tree.column("state", width=200, anchor="w")
    tree.grid(row=2, column=0, sticky="we")
    frm.columnconfigure(0, weight=1)
    empty = ttk.Label(frm, foreground="#666")
    empty.grid(row=4, column=0, sticky="w", pady=(6, 0))
    out = tk.Text(frm, width=10, height=3, state="disabled", wrap="word", relief="flat", background="#f4f4f4")
    out.grid(row=5, column=0, sticky="we", pady=(6, 0))
    out.grid_remove()  # shown once a restore has something to say
    rows = {}

    def say(t):
        out.grid()
        out.configure(state="normal")
        out.insert("end", t + "\n")
        out.see("end")
        out.configure(state="disabled")

    def refresh():
        tree.delete(*tree.get_children())
        rows.clear()
        for b in B.list_backups(root):
            why = b["name"][20:] if b["name"][19:20] == " " and b["name"][20:].startswith(("before ", "last day")) else ""
            when = when_text(b["when"]) + (f" ({why})" if why else "")
            n = len(b["items"])
            parent = tree.insert("", "end", text=when, values=(f"{n} save{'s' if n != 1 else ''}",))
            rows[parent] = ("backup", b, None)
            for s in b["items"]:
                iid = tree.insert(parent, "end", text=s["name"], values=(s["state"],))
                rows[iid] = ("save", b, s)
        empty.configure(text="" if rows else "No backups yet: the game makes one when it starts, once you have "
                                              "saves.")

    def do_restore():
        sel = [rows[i] for i in tree.selection()]
        if not sel:
            messagebox.showinfo("Save backups", "Pick a date, or saves under one, first.")
            return
        backups_picked = {id(b): b for _, b, _ in sel}
        if len(backups_picked) > 1:
            messagebox.showinfo("Save backups", "Pick saves from one date at a time.")
            return
        b = sel[0][1]
        whole = any(kind == "backup" for kind, _, _ in sel) and not B.only_some(b["path"])
        picked = b["items"] if any(kind == "backup" for kind, _, _ in sel) else \
            [s for kind, _, s in sel if kind == "save"]
        when = when_text(b["when"])
        names = "\n".join("   •  " + s["name"] for s in picked) or "   (no saves)"
        if whole:
            what = (f"Restore all saves from {when}?\n\n{names}\n\nThis replaces all your current saves. They're "
                    f"backed up to the save backups folder first.")
        else:
            what = (f"Restore from {when}?\n\n{names}\n\nYour current saves are backed up to the save backups "
                    f"folder first.")
        if not messagebox.askyesno("Restore saves?", what):
            return
        try:
            B.restore(root, b["path"], say=say, ids=None if whole else [s["id"] for s in picked] or None)
        except B.BackupError as e:
            say(f"Stopped: {e}")
        except Exception as e:
            say(f"Something went wrong: {e}")
        refresh()
        refresh_current()

    keep = tk.StringVar(value=str(ST.read(root).get("save_backups", 30)))
    choices = ["0", "15", "30", "50", "100", "250", "1000"]
    if keep.get() not in choices:  # a number set by hand in the settings file stays in the list
        choices = sorted(choices + [keep.get()], key=lambda x: int(x) if x.isdigit() else 0)

    def save_keep(*_):
        n = int(keep.get())
        if ST.read(root).get("save_backups") != n:
            ST.write(root, {"save_backups": n})

    def do_compare():
        """a dynasty save in this backup against the same save now: what changed for each player"""
        sel = [rows[i] for i in tree.selection() if rows[i][0] == "save"]
        if len(sel) != 1:
            messagebox.showinfo("Save backups", "Open a date and pick one save under it first.")
            return
        _, b, sv = sel[0]
        now = B.save_folders(os.path.join(root, "hdd")).get(sv["id"])
        if not now:
            messagebox.showinfo("Save backups", f"\"{sv['name']}\" isn't in your saves now: nothing to compare.")
            return
        frm.winfo_toplevel().config(cursor="watch")
        frm.update_idletasks()
        try:
            import editor05 as E
            import news05 as N
            try:
                db = N.Database(root)
                club = lambda i: db.club(db.franchises[i])
            except Exception:
                club = None
            res = E.compare(sv["path"], now, club)
        except Exception as e:
            messagebox.showinfo("Save backups", f"Can't compare \"{sv['name']}\": {e}\n\n(Comparing works for "
                                                "dynasty and owner mode saves.)")
            return
        finally:
            frm.winfo_toplevel().config(cursor="")
        win = tk.Toplevel(frm.winfo_toplevel())
        win.title(f"{sv['name']}: {when_text(b['when'])} to now")
        win.transient(frm.winfo_toplevel())
        f = ttk.Frame(win, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, wraplength=560, justify="left", text=(
            f"What changed for each player from the backup of {when_text(b['when'])} to the save now: clubs, "
            "contracts, ratings, positions, player info and injuries (not stats).")).pack(anchor="w", pady=(0, 6))
        t = tk.Text(f, width=80, height=22, wrap="word", relief="flat", background="#f4f4f4")
        t.pack(fill="both", expand=True)
        t.tag_configure("name", font=("Segoe UI", 9, "bold"))
        for name, ch in res:
            t.insert("end", name + "\n", "name")
            t.insert("end", "    " + "; ".join(ch) + "\n")
        if not res:
            t.insert("end", "Nothing changed for any player.")
        t.configure(state="disabled")
        ttk.Button(f, text="Close", command=win.destroy).pack(anchor="e", pady=(8, 0))
        centre(win)

    bar = ttk.Frame(frm)
    bar.grid(row=3, column=0, sticky="we", pady=(8, 0))
    ttk.Button(bar, text="Restore…", command=do_restore).pack(side="left")
    ttk.Button(bar, text="Compare with now…", command=do_compare).pack(side="left", padx=6)

    def backup_menu(iid):
        kind, b, sv = rows[iid]
        return [("Restore…", do_restore)] + ([("Compare with now…", do_compare)] if sv else []) + \
            [("Open folder", lambda: open_in_explorer(sv["path"] if sv else b["path"]))]
    right_click_menu(tree, backup_menu)
    ttk.Label(bar, text="Keep").pack(side="left", padx=(16, 4))
    kb = ttk.Combobox(bar, textvariable=keep, values=choices, state="readonly", width=6)
    kb.pack(side="left")
    kb.bind("<<ComboboxSelected>>", save_keep)
    ttk.Label(bar, text="backups").pack(side="left", padx=(4, 0))
    ttk.Button(bar, text="Open backups folder",
               command=lambda: open_in_explorer(os.path.join(root, "save backups"))).pack(side="right")
    ttk.Button(bar, text="Refresh", command=refresh).pack(side="right", padx=6)
    refresh()
    return refresh


def news_only(root, folder):
    """League News for a save, opened in the browser, with no Launcher window (from the game's Tools menu): the
    newest dynasty or owner mode when no folder is given. A problem is shown in a message box and logged."""
    import news05 as N
    import saves05 as S

    def tell(text):
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "League News", 0x40 | 0x40000)  # (information, on top)
        else:
            print(text)
    if not folder:
        try:
            s = next((s for s in S.list_saves(root) if s["type"] in ("Dynasty", "Owner Mode")), None)
        except Exception as e:
            s = None
            log_failure(root, "League News", e)
        if not s:
            return tell("No dynasty or owner mode save yet: save one in the game first.")
        folder = s["folder"]
    try:
        with open(os.path.join(folder, "data.dat"), "rb") as f:
            data = f.read()
        out = N.publish(root, data, os.path.join(root, "league news"))
    except (N.NewsError, OSError) as e:
        return tell(f"No news from that save: {e}.")
    except Exception as e:
        log_failure(root, "League News", e)
        return tell(f"Something went wrong: {e}. It's written to MVP05-Plus-Launcher.log.")
    if os.name == "nt":
        os.startfile(out)
    else:
        import webbrowser
        webbrowser.open("file://" + os.path.abspath(out))


def work_area(win):
    """(left, top, right, bottom) of the screen less the taskbar"""
    if os.name == "nt":
        try:
            import ctypes
            import ctypes.wintypes as W
            r = W.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0):  # (SPI_GETWORKAREA)
                return r.left, r.top, r.right, r.bottom
        except Exception:
            pass
    return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight() - 40


TITLE_BAR, BORDER = 32, 8  # (a window's frame around what Tk sizes: its title bar, and its sides together)


def centre(win, guess=False):
    """a pop-up in the middle of the window it's from (or of the screen, with none showing): Windows opens it in
    the screen's top left otherwise. Kept on the screen above the taskbar, and made smaller to fit when it's
    bigger than that. guess: before it's built, a near guess at its size"""
    try:
        if not guess:
            win.update_idletasks()
        ww, wh = (420, 300) if guess else (win.winfo_reqwidth(), win.winfo_reqheight())
        x0, y0, x1, y1 = work_area(win)
        fw, fh = min(ww, x1 - x0 - BORDER), min(wh, y1 - y0 - TITLE_BAR - BORDER)
        par = win.master.winfo_toplevel() if win.master is not None else None
        if par is not None and par is not win and par.winfo_viewable():
            x = par.winfo_rootx() + (par.winfo_width() - fw) // 2
            y = par.winfo_rooty() + (par.winfo_height() - fh) // 2
        else:
            x, y = x0 + (x1 - x0 - fw) // 2, y0 + (y1 - y0 - fh) // 2
        x = min(max(x, x0), max(x1 - fw - BORDER, x0))
        y = min(max(y, y0), max(y1 - fh - TITLE_BAR - BORDER, y0))
        win.geometry(f"{fw}x{fh}+{x}+{y}" if not guess and (fw < ww or fh < wh) else f"+{x}+{y}")
    except Exception:
        pass


def centre_popups(tk):
    """every tk.Toplevel opens centred on the window it's from: placed near the middle at once, then exactly
    once it's built"""
    if getattr(tk.Toplevel, "_centred", False):
        return
    init = tk.Toplevel.__init__

    def __init__(self, *a, **k):
        init(self, *a, **k)
        centre(self, guess=True)
        self.after_idle(lambda: centre(self))
    tk.Toplevel.__init__ = __init__
    tk.Toplevel._centred = True


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--xbox")
    a.add_argument("--gamecube")
    a.add_argument("--ps2")
    a.add_argument("--dir", default=game_dir())
    a.add_argument("--league-news", nargs="?", const="", metavar="SAVE_FOLDER",
                   help="League News for a save (the newest dynasty or owner mode without one), opened in the browser, "
                        "without the Launcher's window: the game's Tools menu (F10) runs this")
    o = a.parse_args()
    if o.league_news is not None:
        return news_only(o.dir, o.league_news)
    if not (o.xbox or o.gamecube or o.ps2):
        return gui(o.dir)
    try:
        run(o.dir, o.xbox, o.gamecube, o.ps2)
    except discs.DiscError as e:
        raise SystemExit(f"stopped: {e}")


if __name__ == "__main__":
    main()
