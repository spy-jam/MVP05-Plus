"""MVP 06's 27 pitching deliveries and 36 batting stances for MVP 05, as a mod made on the player's own PC from his two games.

  make(root, folder06, say=None)   makes the mod (mods/<NAME>) from the game in root and the one in folder06

A delivery is a bank in data/anims/anims.big, SIGPnnnn (.axt, .ord and .orl; the .ord and .orl one EAGL object), and its
records in datafile.big's datafile.txt: the clip, its times (when the hand opens, the ball leaves, he's ready again), and
the two lists, "Stand_Signature" and "Stretch_Signature", that give each clip its delivery's number. The game has 0 to 58
and room for 128 (7 bits), so MVP 06's go in as 59 to 85, under their own names.

A stance is a bank too, SIGBnnnn, with a clip for each thing the batter does before he swings (STANCE), and a number of 7
bits: the game has 0 to 65, so MVP 06's go in as 66 to 101. MVP 06's have no steps up and back in the box: their idle clip
does for those.

The two games' animations are the same but for two things: a number each part carries after its type (0x1558 in MVP 06,
0x443 in MVP 05), and the last joint, 62 in MVP 06 and 61 in MVP 05, which has no 62 and would write past the player.
"""
import os
import re
import struct

import discs
import mods
import schedules

NAME = "MVP 06 Content"
BEFORE = "MVP 06 Deliveries"  # its name at first
ABOUT = "MVP 06's 27 pitching deliveries and 36 batting stances, made from your own two games. Pick them in the Save Editor."
TITLE06 = 0x4541008D
FIRST, COUNT = 59, 27
FIRST_STANCE, STANCES = 66, 36
# a stance's clips: MVP 05's record and its list, MVP 05's generic clip, MVP 06's record and clip
STANCE = (("Practice", "Practice_Signature", "b_gpractice", "Practice", "walkin"),
          ("ToStance", "ToStance_Signature", "b_gtostance", "StepOutToStance", "stepouttowiggle"),
          ("BatterWiggle", "Normal_Signature", "b_gwiggle", "BatterWiggle", "wiggle"),
          ("Preswing", "Preswing_Signature", "b_gtopreswing", "Preswing", "topreswing"),
          ("AdjustStanceBack", "AdjustStanceBack_Signature", "b_gwigglestepback", "BatterWiggle", "wiggle"),
          ("AdjustStanceFwd", "AdjustStanceFwd_Signature", "b_gwigglestepfwd", "BatterWiggle", "wiggle"))
ANIMS, DATAFILE = "data/anims/anims.big", "data/datafile/datafile.big"
STAMP05, STAMP06, LAST05, LAST06 = 0x443, 0x1558, 61, 62


class WindupError(Exception):
    pass


# ---- .big files ------------------------------------------------------------------------------------------------

def read_big(data):
    """[(name, bytes)] in order"""
    if data[:4] != b"BIGF":
        raise WindupError("not one of the game's .big files")
    count, out, p = struct.unpack_from(">I", data, 8)[0], [], 16
    for _ in range(count):
        at, size = struct.unpack_from(">II", data, p)
        end = data.index(0, p + 8)
        out.append((data[p + 8:end].decode("latin-1"), data[at:at + size]))
        p = end + 1
    return out


def write_big(files):
    head = 16 + sum(9 + len(n) for n, _ in files)
    at, table, body = (head + 15) // 16 * 16, bytearray(), bytearray()
    start = at
    for n, d in files:
        table += struct.pack(">II", start + len(body), len(d)) + n.encode("latin-1") + b"\0"
        body += d + bytes(-len(d) % 16)
    whole = start + len(body)
    out = b"BIGF" + struct.pack("<I", whole) + struct.pack(">II", len(files), head) + table
    return out + bytes(start - len(out)) + bytes(body)


# ---- an animation bank -----------------------------------------------------------------------------------------

def _data_section(whole):
    table, = struct.unpack_from("<I", whole, 32)
    count, = struct.unpack_from("<H", whole, 48)
    for i in range(count):
        s = struct.unpack_from("<10I", whole, table + i * 40)
        if s[1] == 1:
            return s[4], s[5]
    raise WindupError("an animation in MVP 06 isn't laid out as expected")


def bank05(name06, name05, axt, ord_, orl):
    """An MVP 06 bank's three files as MVP 05's"""
    whole = ord_ + orl
    at, size = _data_section(whole)
    b = bytearray(ord_)
    u16 = lambda p: struct.unpack_from("<H", b, at + p)[0]
    u32 = lambda p: struct.unpack_from("<I", b, at + p)[0]
    clips, count = u32(size - 16), u32(size - 28)
    if count > 64:
        raise WindupError("an animation in MVP 06 isn't laid out as expected")

    def stamp(p):
        if u16(p + 2) == STAMP06:
            struct.pack_into("<H", b, at + p + 2, STAMP05)
        elif u16(p + 2) != STAMP05:
            raise WindupError("an animation in MVP 06 isn't laid out as expected")

    def joints(p, n):
        for q in range(at + p, at + p + n):
            if b[q] == LAST06:
                b[q] = LAST05
            elif b[q] > LAST06:
                raise WindupError("an animation in MVP 06 moves a joint MVP 05 doesn't have")

    for i in range(count):
        clip = u32(clips + 4 * i)
        stamp(clip)
        for j in range(u16(clip + 8)):
            p = u32(clip + 12 + 4 * j)
            stamp(p)
            kind = u16(p)
            if kind == 0x12:  # turns: the joints that move, and after their keys those that stay as they are
                keys, moving, still, bits = u16(p + 4), b[at + p + 6], b[at + p + 7], b[at + p + 16]
                block = 1 << bits
                rest = keys % block
                spot = p + 0x12 + moving * 16 + keys // block * ((((block + 1) * moving) * 3 + 1) & ~1)
                if rest:
                    spot += (rest + 1) * moving * 3
                joints(u32(p + 12), moving)
                joints(spot, still)
            elif kind == 0x13:
                joints(u32(p + 12), b[at + p + 6])
    swap = lambda d: bytes(d).replace(name06.encode(), name05.encode())
    return swap(axt), swap(b), swap(orl)


# ---- datafile.txt ----------------------------------------------------------------------------------------------

def _hash(text):
    a = 0x1505
    for c in text.encode("latin-1"):
        a = (a * 33 + c) & 0xFFFFFFFF
    return a


def _name(line):
    m = re.match(r"0x[0-9a-f]+ \d+<([^>]*)>;", line)
    return m and m[1]


def _releases(lines06):
    """{clip: (the ball leaves, ready to run, ready, end)} in frames, from MVP 06's own records"""
    out = {}
    for line in lines06:
        n = _name(line)
        m = n and re.fullmatch(r"pitching\.Pitch\.(Stand|Stretch)\.(\w+)\.AnimInfo", n)
        if m:
            t = {k: float(v) for k, v in re.findall(r"#?(cReleaseBall|cBlend1|cBlend2),[^,]*,([\d.]+)", line)}
            end = re.search(r"#[\d.]+,([\d.]+);", line)
            if len(t) == 3 and end:
                out[m[1], m[2]] = t["cReleaseBall"], t["cBlend2"], t["cBlend1"], float(end[1])
    return out


def _signature(lines, how):
    """{number: clip} of one of the two lists"""
    for line in lines:
        if _name(line) == f"pitching.Pitch.{how}.{how}_Signature":
            return {int(v): c for c, v in re.findall(rf"pitching\.Pitch\.{how}\.(\w+),(\d+)", line)}
    raise WindupError("datafile.txt has no list of deliveries")


def _listed(lines, prefix, which):
    """{number: clip} of one of the batting lists"""
    for line in lines:
        if _name(line) == f"{prefix}.{which}":
            return {int(v): c for c, v in re.findall(rf"{re.escape(prefix)}\.(\w+),(\d+)", line)}
    raise WindupError("datafile.txt has no list of stances")


def _length(lines, name):
    """a clip's last frame"""
    for line in lines:
        if _name(line) == name + ".AnimInfo":
            return float(re.search(r"#[\d.]+,([\d.]+);", line)[1])
    raise WindupError(f"MVP 06's {name} has no times")


def _stances(lines, lines06, here, added):
    """the stances' records, after the generic stance's, and their numbers in the lists"""
    six = _listed(lines06, "batting.BatterWiggle", "Normal_Signature")
    if sorted(six) != list(range(STANCES)):
        raise WindupError("datafile.txt isn't as expected")
    styles = [six[i][:-len("wiggle")] for i in range(STANCES)]
    for kind, list_, model, kind06, part in STANCE:
        prefix = f"batting.{kind}"
        old = f"{prefix}.{model}"
        records = [n for n in here if n == old or n.startswith(old + ".")]
        if len(records) < 3 or max(_listed(lines, prefix, list_)) >= FIRST_STANCE:
            raise WindupError("the game's files have more stances already")
        for i, style in enumerate(styles):
            clip = style + part
            end = _length(lines06, f"batting.{kind06}.{clip}")
            at = {"Practice": {"HoldBat": end * .75}, "ToStance": {"GrabBat": min(20, end * .4), "HandBatIdle": end * .75},
                  "AdjustStanceBack": {"EndSteps": min(16, end - 4), "ToPreSwing": min(18, end - 3)}}.get(
                      kind.replace("Fwd", "Back"), {})
            for r in records:
                line = lines[here[r]].replace(model, clip)
                line = f"0x{_hash(r.replace(old, f'{prefix}.{clip}')):x}" + line[line.index(" "):]
                if r == old + ".AnimInfo":
                    for k, v in at.items():
                        line, n = re.subn(rf"(AnimInfo\.{k},)[\d.]+", lambda m, v=v: f"{m[1]}{v:.6f}", line)
                        if n != 1:
                            raise WindupError("datafile.txt isn't as expected")
                    line = re.sub(r"(#0\.000000,)[\d.]+;", lambda m: f"{m[1]}{end:.6f};", line)
                    line = re.sub(r"SIGB\d{4}", f"SIGB{FIRST_STANCE + i:04d}", line)
                added.setdefault(here[r], []).append(line)
        full = [f"{prefix}.{style}{part}" for style in styles]
        lines[here[f"{prefix}.{list_}"]] = _longer(
            lines[here[f"{prefix}.{list_}"]], ",".join(f"{c},{FIRST_STANCE + i}" for i, c in enumerate(full)))
        lines[here[prefix]] = _longer(lines[here[prefix]], ",".join(full), 5)


def new_text(text05, text06):
    """MVP 05's datafile.txt with MVP 06's deliveries and stances in it"""
    lines, lines06 = text05.split("\n"), text06.split("\n")
    times = _releases(lines06)
    here = {n: i for i, line in enumerate(lines) if (n := _name(line))}
    added = {}  # {the line it goes after: [new lines]}
    for how, model in (("Stand", "p_schillingpitch"), ("Stretch", "p_schillingstretch")):
        old = f"pitching.Pitch.{how}.{model}"
        records = [n for n in here if n == old or n.startswith(old + ".")]
        listed = _signature(lines06, how)
        if len(records) < 9 or sorted(listed) != list(range(COUNT)):
            raise WindupError("datafile.txt isn't as expected")
        if max(_signature(lines, how)) >= FIRST:
            raise WindupError("the game's files have more deliveries already")
        clips = [listed[i] for i in range(COUNT)]
        for i, clip in enumerate(clips):
            if (how, clip) not in times:
                raise WindupError(f"MVP 06's {clip} has no times")
            ball, run, ready, end = times[how, clip]
            for r in records:
                name = r.replace(old, f"pitching.Pitch.{how}.{clip}")
                line = lines[here[r]].replace(model, clip)
                line = f"0x{_hash(name):x}" + line[line.index(" "):]
                if r == old + ".AnimInfo":
                    at = {"HandThrow": 5, "faceidle1": 5, "pushhardcrap": ball * .75, "handidle": ball - 1, "pitch": ball,
                          "faceidle2": ball + 7, "ToCrouchToRun": run, "toReady": ready}
                    for k, v in at.items():
                        line, n = re.subn(rf"(AnimInfo\.{k},)[\d.]+", lambda m, v=v: f"{m[1]}{v:.6f}", line)
                        if n != 1:
                            raise WindupError("datafile.txt isn't as expected")
                    line = re.sub(r"(#0\.000000,)[\d.]+;", lambda m: f"{m[1]}{end:.6f};", line)
                    line = re.sub(r"SIGP\d{4}", f"SIGP{FIRST + i:04d}", line)
                added.setdefault(here[r], []).append(line)
        full = [f"pitching.Pitch.{how}.{c}" for c in clips]
        sig = here[f"pitching.Pitch.{how}.{how}_Signature"]
        lines[sig] = _longer(lines[sig], ",".join(f"{c},{FIRST + i}" for i, c in enumerate(full)))
        group = here[f"pitching.Pitch.{how}"]
        lines[group] = _longer(lines[group], ",".join(full))
    _stances(lines, lines06, here, added)
    out, head = [], None  # (each kind of record opens with a line giving how many follow)
    for i, line in enumerate(lines):
        if re.match(r"0x[0-9a-f]+ \d+ \d+;", line):
            head = len(out)
        out.append(line)
        new = added.get(i, ())
        if new:
            out[head] = re.sub(r"^(\S+ \d+ )(\d+);", lambda m: f"{m[1]}{int(m[2]) + len(new)};", out[head], count=1)
            out += new
    return "\n".join(out)


def _longer(line, more, field=1):
    """a record's list (one of its fields) with more at its end"""
    m = re.match(rf"(.*?;{field} [^;]*?),?(;.*|\r?)$", line, re.S)
    if not m:
        raise WindupError("datafile.txt isn't as expected")
    return f"{m[1]},{more}{m[2]}"


# ---- the mod ---------------------------------------------------------------------------------------------------

def _is06(folder):
    try:
        with open(os.path.join(folder, "default.xbe"), "rb") as f:
            return discs.xbe_title(f.read())[0] == TITLE06
    except (OSError, IndexError, ValueError, struct.error, discs.DiscError):
        return False


def find06(root, *places):
    """The game files of an MVP06-Plus: in one of places, or in a folder beside this one (or beside its own); None if none"""
    for p in places:
        for folder in (os.path.join(p, "assets"), p) if p else ():
            if _is06(folder):
                return folder
    here = os.path.realpath(root)
    for up in (os.path.dirname(here), os.path.dirname(os.path.dirname(here))):
        try:
            names = sorted(os.listdir(up), key=lambda n: ("mvp06" not in n.lower(), n.lower()))
        except OSError:
            continue
        for n in names[:200]:
            for folder in (os.path.join(up, n, "assets"), os.path.join(up, n)):
                if _is06(folder):
                    return folder
    return None


def _read(folder, rel):
    if os.path.isfile(folder):  # (a disc image)
        disc = discs.XboxImage(folder)
        try:
            return disc.read(rel)
        except KeyError:
            raise WindupError("that isn't MVP 06's Xbox disc")
        finally:
            disc.close()
    for sub in ("assets", ""):
        p = os.path.join(folder, sub, *rel.split("/"))
        if os.path.isfile(p):
            with open(p, "rb") as f:
                return f.read()
    raise WindupError(f"there's no {rel} in {folder}")


def files(folder05, folder06, say=lambda text: None):
    """{path: bytes} of the mod"""
    say("Reading the deliveries and stances\u2026")
    anims, six = read_big(_read(folder05, ANIMS)), dict(read_big(_read(folder06, ANIMS)))
    if sum(1 for n, _ in anims if re.fullmatch(r"SIGP\d{4}\.ord", n)) != FIRST:
        raise WindupError("MVP 05's animations have been changed: they have other deliveries already")
    if sum(1 for n, _ in anims if re.fullmatch(r"SIGB\d{4}\.ord", n)) != FIRST_STANCE:
        raise WindupError("MVP 05's animations have been changed: they have other stances already")
    for kind, count, first in (("SIGP", COUNT, FIRST), ("SIGB", STANCES, FIRST_STANCE)):
        new = []
        for i in range(count):
            a, b = f"{kind}{i:04d}", f"{kind}{first + i:04d}"
            if any(a + e not in six for e in (".axt", ".ord", ".orl")):
                raise WindupError("that isn't MVP 06's data/anims/anims.big")
            new += zip((b + ".axt", b + ".ord", b + ".orl"),
                       bank05(a, b, six[a + ".axt"], six[a + ".ord"], six[a + ".orl"]))
        last = max(i for i, (n, _) in enumerate(anims) if n.startswith(kind))
        anims[last + 1:last + 1] = new
    say("Adding their timing\u2026")
    data = read_big(_read(folder05, DATAFILE))
    text = lambda parts: next((schedules.unpacked(d) for n, d in parts if n.lower() == "datafile.txt"), None)
    text05, text06 = text(data), text(read_big(_read(folder06, DATAFILE)))
    if not text05 or not text06:
        raise WindupError("datafile.big has no datafile.txt")
    done = new_text(text05.decode("latin-1"), text06.decode("latin-1")).encode("latin-1")
    say("Packing\u2026")
    data = [(n, schedules.refpack(done) if n.lower() == "datafile.txt" else d) for n, d in data]
    return {ANIMS: write_big(anims), DATAFILE: write_big(data)}


def _rename(root):
    """the mod as it was called at first, under its name now"""
    old, new = (os.path.join(mods.mods_dir(root), n) for n in (BEFORE, NAME))
    if not os.path.isdir(old) or os.path.exists(new):
        return
    items = mods.read_list(root)
    try:
        os.rename(old, new)
    except OSError:
        return
    mods.write_info(root, NAME, {"name": NAME, "description": ABOUT})
    mods.write_list(root, [(NAME if n == BEFORE else n, on) for n, on in items])


def make(root, folder06, say=lambda text: None):
    """the mod, made or made again; its name in the list"""
    got = files(root, folder06, say)
    _rename(root)
    d = os.path.join(mods.mods_dir(root), NAME)
    for rel, b in got.items():
        p = os.path.join(d, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".new", "wb") as f:
            f.write(b)
        os.replace(p + ".new", p)
    mods.write_info(root, NAME, {"name": NAME, "description": ABOUT})
    items = mods.read_list(root)
    if NAME not in [n for n, _ in items]:
        items.append((NAME, True))
    mods.write_list(root, [(n, on or n == NAME) for n, on in items])
    return NAME


def installed(root, field="delivery"):
    """whether it's on, with this in it (it had no stances at first), and hasn't been emptied"""
    _rename(root)
    paths = [os.path.join(mods.mods_dir(root), NAME, *rel.split("/")) for rel in (ANIMS, DATAFILE)]
    if not any(n == NAME and on for n, on in mods.read_list(root)) or not all(map(os.path.isfile, paths)):
        return False
    if field != "stance":
        return True
    with open(paths[0], "rb") as f:
        return b"SIGB%04d.ord" % FIRST_STANCE in f.read(1 << 20)
