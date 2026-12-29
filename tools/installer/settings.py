"""mvp05-settings.toml beside the exe: read, and single values changed in place (comments and the rest of the
file kept as they are). The game reads it when it starts and never writes it."""
import os
import re

FILE = "mvp05-settings.toml"

# what the Settings tab offers, with the shipped file's values as the defaults
DISPLAY_MODES = ["windowed", "borderless", "fullscreen"]
DEFAULTS = {"display_mode": "fullscreen", "width": 0, "height": 0, "render_percent": 100, "fps_cap": 60,
            "vsync": True, "low_latency": False, "anisotropic_filtering": 16, "xbox_720p": True,
            "unlock_all": False, "tv_480p": False, "ultrawide": False}


def _parse(v):
    v = v.split("#", 1)[0].strip() if v.strip()[:1] not in ('"', "'") else v.strip()
    if v[:1] in ('"', "'"):
        return v[1:].partition(v[0])[0]  # (one that isn't closed: to the end of the line)
    if v in ("true", "false"):
        return v == "true"
    for kind in (int, float):
        try:
            return kind(v)
        except ValueError:
            pass
    return v


def _fmt(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return '"' + str(v).replace('"', "") + '"'


def _text(p):
    """The file's text, however an editor saved it: Notepad can put a mark before the first line, or save it as UTF-16
    or in Windows' own letters. It's written back as UTF-8 without the mark, which the game reads."""
    with open(p, "rb") as f:
        b = f.read()
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16", "replace")
    try:
        return b.decode("utf-8-sig")
    except UnicodeDecodeError:
        return b.decode("cp1252", "replace")


def read(root):
    """Every value, a section's as "section.key" (the [keyboard] keys as "keyboard.a" and so on)."""
    out = {}
    try:
        text = _text(os.path.join(root, FILE))
    except OSError:
        return out
    section = ""
    for line in text.splitlines():
        h = re.match(r"\s*\[([A-Za-z0-9_]+)\]\s*(#.*)?$", line)
        if h:
            section = h.group(1) + "."
            continue
        m = re.match(r"\s*([A-Za-z0-9_]+)\s*=\s*(.*)$", line)
        if m:
            out[section + m.group(1)] = _parse(m.group(2))
    return out


def write(root, changes):
    """Each key's line given its new value (its comment after the value kept), or added: a key of the top level
    before the first [section] (a line after it would belong to the section), a "section.key" at the end of its
    section (made at the end of the file if it isn't there)."""
    p = os.path.join(root, FILE)
    try:
        text = _text(p)
    except FileNotFoundError:  # (there but can't be read: that's an error, or the whole file would be lost)
        text = ""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    left = dict(changes)
    section, first_header, ends = "", None, {}  # ends: the line after each section's last key
    seen = set()
    for i, line in enumerate(lines):
        h = re.match(r"\s*\[([A-Za-z0-9_]+)\]\s*(#.*)?$", line)
        if h:
            section = h.group(1) + "."
            ends[section] = i + 1
            if first_header is None:
                first_header = i
            continue
        m = re.match(r"(\s*)([A-Za-z0-9_]+)(\s*=\s*)(.*)$", line)
        if not m:
            if line.strip() and not line.lstrip().startswith("#") and "=" not in line:
                lines[i] = "# " + line  # (a stray line: the game's reader would refuse the whole file for it)
            continue
        if section:
            ends[section] = i + 1
        name = section + m.group(2)
        if name in seen:  # (a key twice: the game's reader would refuse the file for that too)
            lines[i] = "# " + line
            continue
        seen.add(name)
        if name in left:
            rest = m.group(4).strip()
            if rest.startswith('"') and '"' in rest[1:]:
                rest = rest[rest.index('"', 1) + 1:]  # a quoted value may hold a #: its comment is after it
            comment = "  #" + rest.split("#", 1)[1] if "#" in rest else ""
            lines[i] = m.group(1) + m.group(2) + m.group(3) + _fmt(left.pop(name)) + comment
    top = [f"{k} = {_fmt(v)}" for k, v in left.items() if "." not in k]
    in_sections = {}
    for k, v in left.items():
        if "." in k:
            sec, key = k.split(".", 1)
            in_sections.setdefault(sec + ".", []).append(f"{key} = {_fmt(v)}")
    # the sections' own first, from the bottom up so the line numbers above stay right
    for sec in sorted((x for x in in_sections if x in ends), key=lambda x: -ends[x]):
        lines[ends[sec]:ends[sec]] = in_sections.pop(sec)
    for sec, new in in_sections.items():  # sections the file doesn't have
        lines += ["", f"[{sec[:-1]}]"] + new
    if top:
        at = first_header if first_header is not None else len(lines)
        while first_header is not None and at > 0 and (not lines[at - 1].strip() or lines[at - 1].lstrip().startswith("#")):
            at -= 1  # (above the section's own comment and blank line)
        lines[at:at] = top
    tmp = p + ".part"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(nl.join(lines) + nl)
    os.replace(tmp, p)
