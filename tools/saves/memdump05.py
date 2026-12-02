#!/usr/bin/env python3
"""Box score research: a copy of the running game's memory (MVP05.exe's emulated Xbox RAM), with the newest save beside
it, as one zip, to find where the game keeps each player's stats and a finished game's box score. Read only: nothing
in the game or the save is changed. Windows only (the memory patcher's own way in: standings_patcher).

    python memdump05.py <label>

The zip goes in "memory dumps" beside MVP05.exe: mvp05-memory-<label>-<date and time>.zip, holding info.json (when,
the label, each memory region's address and size), region_<address>.bin for each region and save/<folder>/data.dat
(the newest save under hdd/E/UDATA/45410056).

The captures to make, in one dynasty, each right after the step (the label in quotes):
  1. "before": at the season screen, save the dynasty, then capture.
  2. "boxscore": play your next game to the end; on its box score screen, capture.
  3. "after": back at the season screen once the day's other games are done, save, then capture.
  4. "simday": simulate one more day, save, then capture.
"""
import ctypes
import datetime
import json
import os
import sys
import zipfile

import standings_patcher as P

CHUNK = 1 << 20


class DumpError(Exception):
    pass


def exe_path(h):
    """MVP05.exe's own path (the game folder is where it is)"""
    k = ctypes.windll.kernel32
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.c_ulong(len(buf))
    k.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p,
                                             ctypes.POINTER(ctypes.c_ulong)]
    if not k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
        return None
    return buf.value


def newest_save(root):
    """(folder name, path) of the most recently written data.dat among the game's saves, or None"""
    base = os.path.join(root, "hdd", "E", "UDATA", "45410056")
    best = None
    if os.path.isdir(base):
        for d in os.listdir(base):
            p = os.path.join(base, d, "data.dat")
            if os.path.isfile(p) and (best is None or os.path.getmtime(p) > os.path.getmtime(best[1])):
                best = (d, p)
    return best


def read_region(h, base, size):
    """the region's bytes, read a megabyte at a time (a page that won't read comes back as zeros)"""
    out = bytearray()
    for off in range(0, size, CHUNK):
        n = min(CHUNK, size - off)
        got = P.read_small(h, base + off, n)
        out += got + bytes(n - len(got))
    return bytes(out)


def dump(label, say=print):
    if os.name != "nt":
        raise DumpError("reading the running game works on Windows only")
    k = ctypes.windll.kernel32
    P._rpm_types(k)
    pid = P.find_dolphin_pid()
    if not pid:
        raise DumpError("MVP05.exe isn't running")
    h = k.OpenProcess(0x0400 | 0x0010 | 0x1000, False, pid)  # (query, read; query limited for its path)
    if not h:
        raise DumpError("can't open MVP05.exe's memory (try running as administrator)")
    try:
        exe = exe_path(h)
        root = os.path.dirname(exe) if exe else os.getcwd()
        regions = P.find_all_gc_ram(h)
        if not regions:
            raise DumpError("the game's memory wasn't found")
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in label) or "capture"
        folder = os.path.join(root, "memory dumps")
        os.makedirs(folder, exist_ok=True)
        dest = os.path.join(folder, f"mvp05-memory-{safe}-{stamp}.zip")
        info = dict(label=label, time=stamp, exe=exe, regions=[])
        with zipfile.ZipFile(dest + ".part", "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for base, size in regions:
                say(f"reading {size >> 20} MB at {base:#x} ...")
                data = read_region(h, base, size)
                z.writestr(f"region_{base:x}.bin", data)
                info["regions"].append(dict(base=base, size=size, nonzero=sum(1 for i in range(0, len(data), 4096)
                                                                              if any(data[i:i + 4096]))))
            sv = newest_save(root)
            if sv:
                z.write(sv[1], f"save/{sv[0]}/data.dat")
                info["save"] = dict(folder=sv[0], written=datetime.datetime.fromtimestamp(
                    os.path.getmtime(sv[1])).strftime("%Y%m%d-%H%M%S"))
            z.writestr("info.json", json.dumps(info, indent=1))
        os.replace(dest + ".part", dest)
        return dest
    finally:
        k.CloseHandle(h)


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else input("Label for this capture (before, boxscore, after, simday): ")
    try:
        dest = dump(label.strip())
    except DumpError as e:
        print(f"Nothing captured: {e}.")
        return 1
    print(f"Saved {dest} ({os.path.getsize(dest) >> 20} MB).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
