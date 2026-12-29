"""MVP Baseball 2005 dynasty saves (the game's, in hdd beside MVP05.exe): listed, and short seasons' standings
projected to 162 games in the save file, for the Launcher's Tools tab. The save converters come back here later.

  hdd/E/UDATA/45410056/<12-hex folder>/   data.dat, SaveMeta.xbx (UTF-16LE with BOM: "Name=<name> (<type>)"),
                                          saveimage.xbx
"""
import datetime
import json
import struct
import os
import re
import shutil
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "mvp05", "lib")  # (in the Tools exe the modules and their .json tables are bundled)
TITLE = "45410056"
GC_PAYLOAD_OFF, GC_PAYLOAD_LEN = 0x2138, 0x186C00
XB_PAYLOAD_OFF, XB_PAYLOAD_LEN = 0x108, 0x222C00
_lock = threading.Lock()


# a save folder with one of these after its name is a copy, move or restore that was cut short: not a save
CUT_SHORT = (".part", ".restoring", ".old")


class SaveError(Exception):
    pass


def _lib():
    if LIB not in sys.path:
        sys.path.insert(0, LIB)
    import containers
    import gc_checksums
    return containers, gc_checksums


def udata(root):
    return os.path.join(root, "hdd", "E", "UDATA", TITLE)


def game_running():
    if os.name != "nt":
        return False
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq MVP05.exe", "/NH"], capture_output=True, text=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return "mvp05.exe" in r.stdout.lower()
    except OSError:
        return False


def savemeta_name(folder):
    try:
        with open(os.path.join(folder, "SaveMeta.xbx"), "rb") as f:
            b = f.read()
        t = b.decode("utf-16-le" if b[:2] == b"\xff\xfe" else "latin-1").lstrip("﻿")
        for line in t.splitlines():
            if line.startswith("Name="):
                return line[5:].strip()
    except OSError:
        pass
    return ""


def list_saves(root):
    """[{folder, id, name, type, when}] newest first; type is the game's ("Dynasty", "Season", ...)."""
    return _list(udata(root))


def _list(base):
    C, _ = _lib()
    out = []
    if not os.path.isdir(base):
        return out
    for d in os.listdir(base):
        folder = os.path.join(base, d)
        dat = os.path.join(folder, "data.dat")
        if d.endswith(CUT_SHORT) or not os.path.isfile(dat):
            continue
        name, typ = savemeta_name(folder), ""
        try:
            with open(dat, "rb") as f:
                m = C.parse_xbox(f.read(XB_PAYLOAD_OFF))
            name, typ = m["name"] or name, m["typ"]
        except Exception:
            pass
        out.append(dict(folder=folder, id=d, name=name or d, type=typ or "?",
                        when=datetime.datetime.fromtimestamp(os.path.getmtime(dat))))
    return sorted(out, key=lambda s: s["when"], reverse=True)


ONE_SAVE = "one save, backed up by MVP05-Plus Launcher"  # how backup_folder's lists start (backups.py reads it)


def backup_folder(root, folder, why, as_id=None):
    """A copy of one save before the Launcher changes it, as the game's backups are laid out
    (save backups/<date> before <why>/E/UDATA/<title>/<save>, its list written last), so Saves > Backups lists it
    and brings it back; the game counts it with its own when it prunes them."""
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H-%M-%S")
    # (the folder's name without the characters Windows doesn't allow in one: "Save Editor: ..." failed with WinError
    # 267; nor a trailing dot or space, and not too long)
    named = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", why).strip(" .")[:80].rstrip(" .")
    top = os.path.join(root, "save backups", f"{stamp} before {named}")
    n = 2
    while os.path.exists(top):  # a second backup in the same second
        top = os.path.join(root, "save backups", f"{stamp} before {named} ({n})")
        n += 1
    dest = os.path.join(top, "E", "UDATA", TITLE, as_id or os.path.basename(folder))
    shutil.copytree(folder, dest)
    lines = [f"{ONE_SAVE} before {why}"]
    for d, _, files in os.walk(dest):
        for f in sorted(files):
            q = os.path.join(d, f)
            lines.append(f"{os.path.relpath(q, top)}\t{os.path.getsize(q)}")
    with open(os.path.join(top, "backup-contents.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return dest


# A save's folder is named from its name and type as the game shows them, "NAME (Type)": the Xbox library's hash
# (0x3F36B5 in default.xbe): each UTF-16 character in turn, h = (h * 65536 + c) mod (2^48 - 59), written as 12
# upper-case hex digits. Checked on saves the game made (KCRTEST (Dynasty) -> 8D58821E7335). A save put in any other
# folder loads, but the game's next save of that name goes to the folder of the hash: a second copy.
_FOLDER_MOD = (1 << 48) - 59
NAME_MOST = 10  # letters: the GameCube's limit, and room to spare in the Xbox header (16)


def folder_id(name, typ):
    h = 0
    for c in f"{name} ({typ})":
        h = (h * 65536 + ord(c)) % _FOLDER_MOD
    return f"{h:012X}"


def check_name(name):
    """A new save's name, or SaveError: 1 to 10 letters, digits and spaces."""
    name = " ".join(name.split())
    if not name:
        raise SaveError("the save needs a name")
    if len(name) > NAME_MOST:
        raise SaveError(f"a save's name can have {NAME_MOST} letters at most")
    if not all(c.isascii() and (c.isalnum() or c == " ") for c in name):
        raise SaveError("a save's name can have only letters, digits and spaces")
    return name


def renamed(data, name):
    """An Xbox save (rosters, dynasty or owner mode: the same header) under a new name, signed again."""
    import hashlib
    import hmac
    C, _ = _lib()
    b = bytearray(data)
    typ = b[0x88:0xA8].decode("utf-16-le").split("\0")[0]
    b[0x68:0x88] = name.encode("utf-16-le").ljust(0x20, b"\0")[:0x20]
    b[0xA8:0xE8] = f"{name} ({typ})".encode("utf-16-le").ljust(0x40, b"\0")[:0x40]
    key = bytes(16)
    b[0:20] = hmac.new(key, bytes(b[0x50:0x108]), hashlib.sha1).digest()
    b[20:40] = hmac.new(key, bytes(b[0x108:]), hashlib.sha1).digest()
    return bytes(b), typ


def new_save(root, base_folder, data, name, active=True):
    """data (an Xbox save) as a new save called name, with base_folder's picture (one of yours): its folder, or
    SaveError if there's a save of that name already. active False: in the library, not the game."""
    C, _ = _lib()
    name = check_name(name)
    out, typ = renamed(data, name)
    folder = os.path.join(udata(root), folder_id(name, typ))
    if os.path.exists(folder):
        raise SaveError(f"there's a save called \"{name}\" already: pick another name")
    if not active:
        folder = _library_place(root, os.path.basename(folder))
    shutil.rmtree(folder + ".part", ignore_errors=True)  # (left by a copy that was cut short)
    os.makedirs(folder + ".part")
    try:
        img = os.path.join(base_folder, "saveimage.xbx")
        if os.path.isfile(img):
            shutil.copy2(img, os.path.join(folder + ".part", "saveimage.xbx"))
        with open(os.path.join(folder + ".part", "SaveMeta.xbx"), "wb") as f:
            f.write(C.xbox_savemeta(name, typ))
        with open(os.path.join(folder + ".part", "data.dat"), "wb") as f:
            f.write(out)
        os.replace(folder + ".part", folder)
    except OSError:
        shutil.rmtree(folder + ".part", ignore_errors=True)
        raise
    return folder


def copy_save(root, folder, name):
    """A copy of one of your saves under a new name (a dynasty to branch off, say): its folder. In the library when
    the game has SLOTS of the kind already, as it wouldn't show a fifth. Its League News goes on from the original's."""
    _check_not_running()
    with open(os.path.join(folder, "data.dat"), "rb") as f:
        data = f.read()
    new = new_save(root, folder, data, name, room(root, kind_of(folder)))
    carry_history(root, folder, new)
    return new


def rename_save(root, folder, name):
    """One of your saves under a new name, in the folder the game uses for it (backed up first): its folder. Its
    League News and its earlier backups go with it."""
    _check_not_running()
    with open(os.path.join(folder, "data.dat"), "rb") as f:
        data = f.read()
    name = check_name(name)
    if os.path.exists(os.path.join(udata(root), folder_id(name, kind_of(folder)))):
        raise SaveError(f"there's a save called \"{name}\" already: pick another name")
    backup_folder(root, folder, "renaming")
    new = new_save(root, folder, data, name)
    carry_history(root, folder, new)
    shutil.rmtree(folder)
    return new


# ---- what's kept by a save's name ---------------------------------------------------------------------------------
# League News keeps each save's record by its id (folder_id: its name and kind) in "league news" and its editions by
# its name, and the backups are looked up by the id: a save under a new name takes a copy of the first two, and a list
# (save backups/names.json: {id: [[an id it had before, until when]]}) finds the last
NAMES = "names.json"


def _names(root):
    try:
        with open(os.path.join(root, "save backups", NAMES), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def backup_files(root, sid):
    """[(a backup's folder name, the save's data.dat in it)] of every backup of the save with this id, oldest first;
    the ones from before it had this name (renamed, or copied from another) too"""
    names, ids, todo = _names(root), [], [(sid, "~")]
    while todo:
        i, until = todo.pop()
        if any(i == j for j, _ in ids):
            continue
        ids.append((i, until))
        todo += [(o, min(until, t)) for o, t in names.get(i, [])]
    base, out = os.path.join(root, "save backups"), []
    try:
        stamps = sorted(os.listdir(base))
    except OSError:
        return out
    for st in stamps:
        for i, until in ids:
            f = os.path.join(base, st, "E", "UDATA", TITLE, i, "data.dat")
            if st[:19] <= until and os.path.isfile(f):
                out.append((st, f))
                break
    return out


def carry_history(root, old_folder, new_folder):
    """The old save's League News (its record, box scores and editions) and earlier backups for the new one, made from
    it; whatever an older save of the new name left there is replaced. Never a reason for the save itself to fail."""
    kind = kind_of(new_folder)
    was, now = name_of(old_folder), name_of(new_folder)
    a, b = folder_id(was, kind), folder_id(now, kind)
    if a == b:
        return
    try:
        news = os.path.join(root, "league news")
        for sub, tails in (("box scores", (".json", "-last.json", "-ledger.json")), ("trade snapshots", (".json",))):
            for t in tails:
                src, dst = (os.path.join(news, sub, i + t) for i in (a, b))
                if os.path.isfile(src):
                    shutil.copy2(src, dst)
                elif os.path.isfile(dst):
                    os.remove(dst)
        safe = lambda n: "".join(c if c.isalnum() or c in " -_" else "_" for c in n).strip() or "save"
        src, dst = os.path.join(news, safe(was)), os.path.join(news, safe(now))
        if os.path.isdir(src) and not os.path.exists(dst):
            shutil.copytree(src, dst)
        import draft05
        draft05.carry(root, a, b)
        names = _names(root)
        names[b] = [[a, datetime.datetime.now().strftime("%Y-%m-%d %H-%M-%S")]]
        os.makedirs(os.path.join(root, "save backups"), exist_ok=True)
        path = os.path.join(root, "save backups", NAMES)
        with open(path + ".part", "w", encoding="utf-8") as f:
            json.dump(names, f)
        os.replace(path + ".part", path)
    except OSError:
        pass


def delete_save(root, folder):
    """One of your saves taken out of the game's list: backed up first (Saves > Backups brings it back)."""
    _check_not_running()
    b = backup_folder(root, folder, "deleting")
    shutil.rmtree(folder)
    return b


# ---- the save library -------------------------------------------------------------------------------------------
# The game lists four saves of a kind at most (FORMAT_NOTES 3.11: four slot objects in its save screen), so the
# Launcher keeps the rest beside MVP05.exe in "save library", each in the folder the game gave it, and moves them in
# and out of hdd/E/UDATA/45410056 whole. Nothing in a save is changed by moving it.
LIBRARY = "save library"
SLOTS = 4  # saves of one kind the game shows


def library(root):
    return os.path.join(root, LIBRARY)


def list_library(root):
    """The saves put away: as list_saves, newest first."""
    return _list(library(root))


def kind_of(folder):
    """A save's kind from its header ("Dynasty", "Owner Mode", "Rosters" ...), or "?"."""
    C, _ = _lib()
    try:
        with open(os.path.join(folder, "data.dat"), "rb") as f:
            return C.parse_xbox(f.read(XB_PAYLOAD_OFF))["typ"] or "?"
    except Exception:
        return "?"


def name_of(folder):
    try:
        with open(os.path.join(folder, "data.dat"), "rb") as f:
            return f.read(0x88)[0x68:0x88].decode("utf-16-le").split("\0")[0] or savemeta_name(folder)
    except (OSError, UnicodeDecodeError):
        return savemeta_name(folder)


def in_game(root, kind):
    """The game's saves of one kind (list_saves' entries)."""
    return [s for s in list_saves(root) if s["type"] == kind]


def _move(src, dest):
    """A save's folder moved whole: renamed in place when it can be (the same drive), else copied and then removed,
    so a move cut short leaves the save where it was."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    try:
        os.replace(src, dest)
        return
    except OSError:
        pass
    shutil.rmtree(dest + ".part", ignore_errors=True)
    shutil.copytree(src, dest + ".part")
    os.replace(dest + ".part", dest)
    shutil.rmtree(src)


def room(root, kind):
    """Whether the game has room for one more save of this kind."""
    return len(in_game(root, kind)) < SLOTS


def _library_place(root, base):
    """A free folder in the library for a save of this id ("<id> 2" ... beside one there already)."""
    dest, n = os.path.join(library(root), base), 2
    while os.path.exists(dest):
        dest = os.path.join(library(root), f"{base} {n}")
        n += 1
    return dest


def put_away(root, folder):
    """One of the game's saves moved into the library: its folder there. A save of the same name put away before
    stays; this one goes beside it ("<id> 2" ...)."""
    _check_not_running()
    dest = _library_place(root, os.path.basename(folder))
    _move(folder, dest)
    return dest


class SlotsFull(SaveError):
    """The game has SLOTS saves of this kind already: .kind, .saves (theirs, to choose one to put away)."""

    def __init__(self, kind, saves):
        super().__init__(f"the game shows {SLOTS} {kind} saves at most, and it has {len(saves)}: put one away first")
        self.kind, self.saves = kind, saves


class NameTaken(SaveError):
    """The game has a save of this name and kind already."""


def bring_back(root, lib_folder, name=None):
    """A save from the library moved back into the game: its folder there. name: under a new name (when the game
    has one of the same name and kind). SlotsFull or NameTaken when it can't go back as it is."""
    _check_not_running()
    kind = kind_of(lib_folder)
    have = in_game(root, kind)
    if len(have) >= SLOTS:
        raise SlotsFull(kind, have)
    if name is not None:
        with open(os.path.join(lib_folder, "data.dat"), "rb") as f:
            data = f.read()
        new = new_save(root, lib_folder, data, name)
        carry_history(root, lib_folder, new)
        shutil.rmtree(lib_folder)
        return new
    dest = os.path.join(udata(root), folder_id(name_of(lib_folder), kind))
    if os.path.exists(dest):
        raise NameTaken(f"the game has a {kind} save called \"{name_of(lib_folder)}\" already")
    _move(lib_folder, dest)
    return dest


def swap(root, game_folder, lib_folder, name=None):
    """A game save put away and a library save brought back in its place: (the first's folder in the library, the
    second's in the game). If the second can't go back, the first is put back where it was."""
    _check_not_running()
    away = put_away(root, game_folder)
    try:
        return away, bring_back(root, lib_folder, name)
    except Exception:
        _move(away, game_folder)
        raise


def delete_from_library(root, lib_folder):
    """A save in the library deleted: backed up first, as deleting from the game is."""
    b = backup_folder(root, lib_folder, "deleting from the library",
                      folder_id(name_of(lib_folder), kind_of(lib_folder)))
    shutil.rmtree(lib_folder)
    return b


def _check_not_running():
    if game_running():
        raise SaveError("close MVP05.exe first: the game keeps its saves open while it runs")


MLB_TEAMS = ["ANA", "OAK", "SEA", "TEX", "CWS", "CLE", "DET", "KC", "MIN", "BAL", "BOS", "NYY", "TB", "TOR", "ARI",
             "COL", "LAD", "SD", "SF", "CHC", "CIN", "HOU", "MIL", "PIT", "STL", "ATL", "FLA", "WAS", "NYM", "PHI"]
POST_ROSTER_KEY = b"\x6a\xbc\x3d\x69"
MARKER = b"\x0d\xf0\xef\xbe"
MLB_SCHEDULE_CAP = 2442


def project(w, l, games=162):
    """The memory patcher's projection: the same winning percentage over a full season."""
    gp = w + l
    if gp == 0:
        return games // 2, games - games // 2
    pw = max(0, min(games, round(w / gp * games)))
    return pw, games - pw


def _standings_at(payload):
    q = payload.find(POST_ROSTER_KEY, 0x12000)
    if q < 0:
        raise SaveError("couldn't find the standings in this save (no post-roster table)")
    t = q + 4
    # [W][L] before the All-Star break and [W][L] after it (0-0 until then): the record is the sum, as the in-game
    # projector (src/common/standings.cpp, format B) reads it
    recs = [(payload[t + 4 * i] + payload[t + 4 * i + 2], payload[t + 4 * i + 1] + payload[t + 4 * i + 3])
            for i in range(30)]
    if any(w > 162 or l > 162 for w, l in recs):
        raise SaveError("the standings table isn't laid out as expected; nothing written")
    return t, recs


def _schedule_progress(payload):
    """(played, scheduled) games in the MLB schedule."""
    marks = []
    i = payload.find(MARKER)
    while i >= 0 and len(marks) < 7:
        marks.append(i)
        i = payload.find(MARKER, i + 4)
    if len(marks) < 4:
        return None
    p = marks[2] + 4
    n = struct.unpack_from("<I", payload, p)[0]
    if n > MLB_SCHEDULE_CAP:
        return None
    played = sum(1 for k in range(n) if (struct.unpack_from("<H", payload, p + 4 + 28 * k + 2)[0] >> 11) & 0x1F)
    return played, n


def read_standings(folder):
    """{name, records [(team, W, L)], played, scheduled, season} of a dynasty save; season: games per team, from the
    schedule's size (every game has two teams), when the schedule was found."""
    C, _ = _lib()
    with open(os.path.join(folder, "data.dat"), "rb") as f:
        xf = f.read()
    m = C.parse_xbox(xf)
    if m.get("typ") not in ("Dynasty", "Owner Mode"):
        raise SaveError(f"that's a {m.get('typ')} save: standings are in dynasty and owner mode saves")
    _, recs = _standings_at(m["payload"])
    prog = _schedule_progress(m["payload"]) or (None, None)
    season = round(prog[1] * 2 / len(MLB_TEAMS)) if prog[1] else None
    return dict(name=m["name"], records=[(t, w, l) for t, (w, l) in zip(MLB_TEAMS, recs)],
                played=prog[0], scheduled=prog[1], season=season)


def patch_standings(root, folder, games=162, say=print):
    """Every MLB team's record projected to `games` games in the save (backed up first)."""
    _check_not_running()
    C, _ = _lib()
    dat = os.path.join(folder, "data.dat")
    with open(dat, "rb") as f:
        xf = f.read()
    m = C.parse_xbox(xf)
    if m.get("typ") not in ("Dynasty", "Owner Mode"):
        raise SaveError(f"that's a {m.get('typ')} save: pick a dynasty or owner mode save")
    if not C.verify_xbox(xf):
        raise SaveError("that save's signature doesn't check out; it's left as it is")
    payload = bytearray(m["payload"])
    t, recs = _standings_at(payload)
    if not any(w + l for w, l in recs):
        raise SaveError("no MLB team has played a game in this save yet")
    if not all(w + l for w, l in recs):  # (in the postseason the game keeps the playoffs' records there)
        raise SaveError("not every club has a record in this save: the playoffs have started, or the season has just "
                        "begun. Use a save from after the last regular season game")
    if all(w + l == games for w, l in recs):
        raise SaveError(f"every team already has {games} games: this save's standings are already projected")
    for i, (w, l) in enumerate(recs):
        pw, pl = project(w, l, games)
        if payload[t + 4 * i + 2] or payload[t + 4 * i + 3]:  # past the break: half the season in each, as in-game
            w1, l1 = pw // 2, pl // 2
            payload[t + 4 * i:t + 4 * i + 4] = bytes((w1, l1, pw - w1, pl - l1))
        else:
            payload[t + 4 * i], payload[t + 4 * i + 1] = pw, pl
    out = C.build_xbox(xf, dict(name=m["name"], typ=m["typ"], flags=m["flags"], payload=bytes(payload)))
    if not C.verify_xbox(out):
        raise SaveError("the patched save didn't pass its signature check; nothing written")
    b = backup_folder(root, folder, "standings patch")
    say(f"Backed up the save to {os.path.relpath(b, root)}")
    with open(dat + ".part", "wb") as f:
        f.write(out)
    os.replace(dat + ".part", dat)
    say(f"Done: {m['name']}'s standings are projected to {games} games. Load it in the game and advance to the "
        f"playoffs, then save.")
