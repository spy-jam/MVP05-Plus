"""Add to Steam (Settings tab): the game as a non-Steam game in each Steam account on this computer, with artwork
made from your own disc's title image (a grid capsule, a portrait capsule, a hero banner and a logo) and its icon.
Under Proton (SteamOS, Linux), the entry is set to run with Proton and gets the GameCube adapter's launch option.

Steam keeps non-Steam games in userdata/<account>/config/shortcuts.vdf (binary VDF) and their artwork in
userdata/<account>/config/grid (<id>.png, <id>p.png, <id>_hero.png, <id>_logo.png). Steam reads that file when it
starts and writes it back when it closes, so it's changed with Steam closed (the button says so when it isn't).
"""
import binascii
import glob
import os
import re
import struct

NAME = "MVP 05 Plus"
GC_OPTION = "sh -c 'B=\"{dir}/gcbridge\"; chmod +x \"$B\"; \"$B\" & exec \"$@\"' sh %command%"


# ---- where things are -------------------------------------------------------------------------------------------------

def unix_path(p):
    """Under Wine (Proton): the Linux path of a Windows path, else None"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        k = ctypes.windll.kernel32
        fn = k.wine_get_unix_file_name
    except (AttributeError, OSError):
        return None
    fn.restype = ctypes.c_void_p
    fn.argtypes = [ctypes.c_wchar_p]
    r = fn(os.path.abspath(p))
    if not r:
        return None
    s = ctypes.string_at(r).decode("utf-8", "replace")
    try:
        k.HeapFree(k.GetProcessHeap(), 0, ctypes.c_void_p(r))
    except Exception:
        pass
    return s


def on_linux():
    """running under Wine or Proton (SteamOS, Linux)"""
    return unix_path(os.path.expanduser("~")) is not None or os.path.isdir("Z:\\etc")


def steam_dirs():
    """Steam's folders that have accounts in them (userdata), as paths this program can open"""
    out = []
    if on_linux():
        homes = glob.glob("Z:\\home\\*") + ["Z:\\root"]
        for h in homes:
            for rel in (".steam\\steam", ".local\\share\\Steam", ".var\\app\\com.valvesoftware.Steam\\.local\\share\\Steam",
                        ".steam\\root"):
                out.append(os.path.join(h, rel))
    elif os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                out.append(winreg.QueryValueEx(key, "SteamPath")[0].replace("/", "\\"))
        except OSError:
            pass
        out += [os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Steam"),
                os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Steam")]
    else:  # (a Linux Python, for testing)
        h = os.path.expanduser("~")
        out += [os.path.join(h, ".steam/steam"), os.path.join(h, ".local/share/Steam")]
    seen, found = set(), []
    for d in out:
        try:
            real = os.path.realpath(d)
        except OSError:
            continue
        if real not in seen and os.path.isdir(os.path.join(d, "userdata")):
            seen.add(real)
            found.append(d)
    return found


def accounts(steam):
    """the account folders: userdata/<id> with a config folder (not 0, Steam's anonymous one)"""
    out = []
    for d in glob.glob(os.path.join(steam, "userdata", "*")):
        if os.path.basename(d).isdigit() and os.path.basename(d) != "0" and os.path.isdir(os.path.join(d, "config")):
            out.append(d)
    return out


def steam_running():
    """Steam open right now (its changes to shortcuts.vdf would win when it closes)"""
    if on_linux():
        try:
            for d in glob.glob("Z:\\proc\\[0-9]*"):
                try:
                    with open(os.path.join(d, "comm")) as f:
                        if f.read().strip() in ("steam", "steamwebhelper"):
                            return True
                except OSError:
                    pass
        except OSError:
            pass
        return False
    if os.name == "nt":
        import subprocess
        try:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq steam.exe", "/NH"], capture_output=True, text=True,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            return "steam.exe" in out.lower()
        except OSError:
            return False
    return False


# ---- binary VDF (shortcuts.vdf) ----------------------------------------------------------------------------------------

def vdf_load(data):
    """shortcuts.vdf -> nested dicts (map 0x00, string 0x01 -> str, int 0x02 -> int)"""
    def read_map(p):
        out = {}
        while True:
            t = data[p]
            p += 1
            if t == 0x08:
                return out, p
            e = data.index(b"\0", p)
            key = data[p:e].decode("utf-8", "surrogateescape")
            p = e + 1
            if t == 0x00:
                out[key], p = read_map(p)
            elif t == 0x01:
                e = data.index(b"\0", p)
                out[key] = data[p:e].decode("utf-8", "surrogateescape")
                p = e + 1
            elif t == 0x02:
                out[key] = struct.unpack_from("<i", data, p)[0]
                p += 4
            elif t == 0x07:
                out[key] = ("u64", struct.unpack_from("<Q", data, p)[0])
                p += 8
            else:
                raise ValueError(f"shortcuts.vdf: unknown field type {t}")
    if not data:
        return {"shortcuts": {}}
    out, _ = read_map(0)
    return out


def vdf_dump(obj):
    def write_map(m):
        b = bytearray()
        for k, v in m.items():
            kb = k.encode("utf-8", "surrogateescape") + b"\0"
            if isinstance(v, dict):
                b += b"\x00" + kb + write_map(v)
            elif isinstance(v, tuple) and v[0] == "u64":
                b += b"\x07" + kb + struct.pack("<Q", v[1])
            elif isinstance(v, int):
                b += b"\x02" + kb + struct.pack("<i", v)
            else:
                b += b"\x01" + kb + str(v).encode("utf-8", "surrogateescape") + b"\0"
        return bytes(b) + b"\x08"
    return write_map(obj)  # (as Steam ends it: one 0x08 for the list, one for the file)


def read_list(path):
    """shortcuts.vdf: (its bytes, its dicts). A missing file is an empty list; one that's there but can't be read, or that
    wouldn't be written back exactly as it was, raises OSError, so it's never replaced."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return b"", {"shortcuts": {}}
    try:
        d = vdf_load(data)
        if data and data not in (vdf_dump(d), vdf_dump(d) + b"\x08"):  # (MVP05-Plus once wrote an 0x08 too many)
            raise ValueError("it doesn't read back the same")
        if not isinstance(d.get("shortcuts"), dict):
            raise ValueError("it has no list of shortcuts")
    except (ValueError, IndexError, struct.error) as ex:
        raise OSError(f"Steam's list of games ({path}) can't be changed safely, so it was left alone: {ex}") from None
    return data, d


def write_list(path, before, d):
    """the new list, with the one it replaces kept beside it (.before-mvp05). No copy, no change."""
    if before:
        with open(path + ".before-mvp05", "wb") as f:
            f.write(before)
    tmp = path + ".mvp05"
    with open(tmp, "wb") as f:
        f.write(vdf_dump(d))
    os.replace(tmp, path)


def app_id(exe, name=NAME):
    """the id Steam gives a non-Steam game (its artwork's file names): crc32 of exe + name, top bit set"""
    return (binascii.crc32((exe + name).encode("utf-8")) & 0xFFFFFFFF) | 0x80000000


def _signed(u):
    return u - (1 << 32) if u >= 1 << 31 else u


# ---- artwork ------------------------------------------------------------------------------------------------------

def _font(size):
    from PIL import ImageFont
    for f in ("C:\\Windows\\Fonts\\segoeuib.ttf", "C:\\Windows\\Fonts\\arialbd.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "Z:\\usr\\share\\fonts\\truetype\\dejavu\\DejaVuSans-Bold.ttf"):
        if os.path.isfile(f):
            return ImageFont.truetype(f, size)
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def artwork(xbe_path):
    """{suffix: PIL image}: "" (grid, 920 x 430), "p" (portrait, 600 x 900), "_hero" (1920 x 620), "_logo" (a
    transparent title): the disc's title image on a field of its own colours, with the game's name"""
    from PIL import Image, ImageDraw, ImageFilter
    import title_icon
    with open(xbe_path, "rb") as f:
        art = title_icon.title_image(f.read()).convert("RGBA")
    # MVP 2005's title image is a round badge on black: keep the badge (a round mask, its edge softened)
    big = art.resize((512, 512), Image.LANCZOS)
    mask = Image.new("L", (512, 512), 0)
    ImageDraw.Draw(mask).ellipse((10, 10, 501, 501), fill=255)
    big.putalpha(mask.filter(ImageFilter.GaussianBlur(2)))
    art = big
    out = {}

    def canvas(w, h):
        bg = art.convert("RGB").resize((max(w, h), max(w, h)), Image.BILINEAR).filter(ImageFilter.GaussianBlur(max(w, h) // 18))
        bg = bg.crop(((bg.width - w) // 2, (bg.height - h) // 2, (bg.width - w) // 2 + w, (bg.height - h) // 2 + h))
        dark = Image.new("RGB", (w, h), (10, 14, 24))
        return Image.blend(bg, dark, 0.45)

    def title(img, box, size):
        d = ImageDraw.Draw(img)
        f = _font(size)
        x0, y0, x1, y1 = box
        t1, t2 = "MVP 05", "PLUS"
        f2 = _font(int(size * 0.6))
        w1 = d.textlength(t1, font=f)
        w2 = d.textlength(t2, font=f2)
        cx = (x0 + x1) / 2
        y = y0
        d.text((cx - w1 / 2 + 3, y + 3), t1, font=f, fill=(0, 0, 0, 160))
        d.text((cx - w1 / 2, y), t1, font=f, fill=(255, 255, 255, 255))
        y += size * 1.05
        d.text((cx - w2 / 2 + 2, y + 2), t2, font=f2, fill=(0, 0, 0, 160))
        d.text((cx - w2 / 2, y), t2, font=f2, fill=(255, 205, 64, 255))

    # grid capsule: the art on the left, the name on the right
    g = canvas(920, 430).convert("RGBA")
    g.alpha_composite(art.resize((340, 340), Image.LANCZOS), (45, 45))
    title(g, (420, 120, 900, 400), 96)
    out[""] = g
    # portrait: the art above the name
    p = canvas(600, 900).convert("RGBA")
    p.alpha_composite(art.resize((440, 440), Image.LANCZOS), (80, 110))
    title(p, (0, 600, 600, 880), 110)
    out["p"] = p
    # hero: wide, the art to the side (the logo goes over the middle)
    hero = canvas(1920, 620).convert("RGBA")
    hero.alpha_composite(art.resize((520, 520), Image.LANCZOS), (1320, 50))
    out["_hero"] = hero
    logo = Image.new("RGBA", (800, 300), (0, 0, 0, 0))
    title(logo, (0, 20, 800, 300), 130)
    out["_logo"] = logo
    return out


# ---- adding and removing ---------------------------------------------------------------------------------------------

def _entry(exe, start_dir, icon, options, appid):
    return {"appid": _signed(appid), "AppName": NAME, "Exe": f'"{exe}"', "StartDir": f'"{start_dir}"', "icon": icon,
            "ShortcutPath": "", "LaunchOptions": options, "IsHidden": 0, "AllowDesktopConfig": 1, "AllowOverlay": 1,
            "OpenVR": 0, "Devkit": 0, "DevkitGameID": "", "DevkitOverrideAppID": 0, "LastPlayTime": 0,
            "FlatpakAppID": "", "tags": {}}


def _ours(sc, exe):
    f = {k.lower(): v for k, v in sc.items()}  # (Steam has written these names in different cases)
    return f.get("appname") == NAME or bool(exe) and str(f.get("exe", "")).strip('"') == exe


def status(root):
    """(added in how many accounts, how many accounts there are)"""
    have = total = 0
    for steam in steam_dirs():
        for acc in accounts(steam):
            total += 1
            try:
                _, d = read_list(os.path.join(acc, "config", "shortcuts.vdf"))
            except OSError:
                continue
            if any(_ours(s, "") for s in d.get("shortcuts", {}).values() if isinstance(s, dict)):
                have += 1
    return have, total


def _set_compat(steam, appid, tool="proton_experimental"):
    """config/config.vdf (text): the game runs with Proton (CompatToolMapping), as Steam's Properties > Compatibility"""
    path = os.path.join(steam, "config", "config.vdf")
    try:  # (newline="": its line ends stay as they are, though this is Windows' Python under Proton)
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            text = f.read()
    except OSError:
        return False
    before = text
    entry = f'\t\t\t\t\t"{appid}"\n\t\t\t\t\t{{\n\t\t\t\t\t\t"name"\t\t"{tool}"\n\t\t\t\t\t\t"config"\t\t""\n' \
            f'\t\t\t\t\t\t"priority"\t\t"250"\n\t\t\t\t\t}}\n'
    if f'"{appid}"' in text:
        return True
    m = re.search(r'"CompatToolMapping"\s*\{\r?\n', text)
    if not m:
        m2 = re.search(r'"Steam"\s*\{\r?\n', text)
        if not m2:
            return False
        text = text[:m2.end()] + '\t\t\t\t"CompatToolMapping"\n\t\t\t\t{\n' + entry + "\t\t\t\t}\n" + text[m2.end():]
    else:
        text = text[:m.end()] + entry + text[m.end():]
    tmp = path + ".mvp05"
    try:
        for name, t in ((path + ".before-mvp05", before), (tmp, text)):  # (no copy, no change)
            with open(name, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
                f.write(t)
        os.replace(tmp, path)
    except OSError:  # (the game's in the list all the same; Proton can be picked in its Properties)
        return False
    return True


def add(root):
    """the game into every Steam account here, with its artwork: -> a sentence saying what was done"""
    game = os.path.join(root, "MVP05.exe")
    if not os.path.isfile(game):
        raise OSError("MVP05.exe isn't here")
    steams = steam_dirs()
    if not steams:
        raise OSError("Steam isn't installed here (no Steam folder with accounts was found)")
    linux = on_linux()
    exe = unix_path(game) if linux else game
    start = os.path.dirname(exe) if linux else root
    ico = os.path.join(root, "mvp05.ico")
    icon = (unix_path(ico) if linux else ico) if os.path.isfile(ico) else ""
    options = GC_OPTION.format(dir=start) if linux else ""
    appid = app_id(f'"{exe}"')
    art = {}
    xbe = os.path.join(root, "assets", "default.xbe")
    if os.path.isfile(xbe):
        try:
            art = artwork(xbe)
        except Exception:  # (no artwork: the entry still works)
            art = {}
    # every list is read before any is changed: one that can't be read stops it here
    lists = {acc: read_list(os.path.join(acc, "config", "shortcuts.vdf")) for steam in steams for acc in accounts(steam)}
    n = 0
    for steam in steams:
        for acc in accounts(steam):
            path = os.path.join(acc, "config", "shortcuts.vdf")
            before, d = lists[acc]
            sc = d["shortcuts"]
            keep = [v for v in sc.values() if isinstance(v, dict) and not _ours(v, exe)]
            keep.append(_entry(exe, start, icon, options, appid))
            d["shortcuts"] = {str(i): v for i, v in enumerate(keep)}
            write_list(path, before, d)
            grid = os.path.join(acc, "config", "grid")
            os.makedirs(grid, exist_ok=True)
            for suffix, im in art.items():
                im.save(os.path.join(grid, f"{appid}{suffix}.png"))
            if icon:
                try:
                    from PIL import Image
                    Image.open(ico).save(os.path.join(grid, f"{appid}_icon.png"))
                except Exception:
                    pass
            n += 1
        if linux:
            _set_compat(steam, appid)
    if not n:
        raise OSError("Steam has no accounts here yet: sign in to Steam once, then try again")
    return n


def remove(root):
    """the game out of every Steam account here, its artwork with it: -> how many accounts had it. An account whose list
    can't be read or saved is left alone; when that leaves nothing done, its error says so"""
    n, wrong = 0, None
    for steam in steam_dirs():
        for acc in accounts(steam):
            path = os.path.join(acc, "config", "shortcuts.vdf")
            try:
                before, d = read_list(path)
                sc = d["shortcuts"]
                ours = [v for v in sc.values() if isinstance(v, dict) and _ours(v, "")]
                if not ours:
                    continue
                keep = [v for v in sc.values() if not (isinstance(v, dict) and _ours(v, ""))]
                d["shortcuts"] = {str(i): v for i, v in enumerate(keep)}
                write_list(path, before, d)
            except OSError as ex:
                wrong = wrong or ex
                continue
            for v in ours:
                appid = next((q for k, q in v.items() if k.lower() == "appid" and isinstance(q, int)), 0) & 0xFFFFFFFF
                if not appid:
                    continue
                for f_ in glob.glob(os.path.join(glob.escape(os.path.join(acc, "config", "grid")), f"{appid}*.png")):
                    try:
                        os.remove(f_)
                    except OSError:
                        pass
            n += 1
    if wrong and not n:
        raise wrong
    return n
