#!/usr/bin/env python3
"""Box scores from the running game: while MVP05.exe plays, the game keeps the box score of the game being played
in memory (FORMAT_NOTES 3.12: two team blocks with their "IG Stat DB" stat objects, read by boxscan05.xbox_box).
This watches for it, read only, and when a game's box score leaves memory (the box score screen closed, or the
game quit), keeps the last one seen in <game>/league news/box scores/live.json. League News matches each to the
save's game by the clubs and the line score (news05.gather_boxes), so a game quit halfway or an exhibition game
never shows. The Launcher runs watch() beside the game; Windows only.

    python boxwatch05.py        (watches until MVP05.exe closes)
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boxscan05 as BS  # noqa: E402

RAM = 64 << 20
LIVE = ("league news", "box scores", "live.json")
KEEP = 200  # (the newest box scores kept in live.json: League News moves the ones it matches into its own file)


class Ram:
    """MVP05.exe's emulated Xbox RAM (the first 64 MB region), read a piece at a time"""

    def __init__(self):
        import ctypes
        import standings_patcher as P
        self.P, self.k = P, ctypes.windll.kernel32
        P._rpm_types(self.k)
        pid = P.find_dolphin_pid()
        if not pid:
            raise OSError("MVP05.exe isn't running")
        self.h = self.k.OpenProcess(0x0400 | 0x0010, False, pid)
        if not self.h:
            raise OSError("can't read MVP05.exe's memory")
        regions = [(b, s) for b, s in P.find_all_gc_ram(self.h) if s == RAM]
        if not regions:
            self.close()
            raise OSError("the game's memory wasn't found yet")
        self.base = regions[0][0]

    def read(self, off, n):
        got = self.P.read_small(self.h, self.base + off, n)
        return got + bytes(n - len(got))

    def all(self):
        out = bytearray()
        for off in range(0, RAM, 1 << 20):
            out += self.read(off, 1 << 20)
        return bytes(out)

    def close(self):
        if getattr(self, "h", None):
            self.k.CloseHandle(self.h)
            self.h = None


def snapshot(ram, where):
    """(the box score now or None, its block offset): read around the last place it was (a few KB), else found in
    the whole RAM"""
    if where is not None:
        cache = {}

        def read(off, n):  # (each piece once a look)
            if (off, n) not in cache:
                cache[(off, n)] = ram.read(off, n)
            return cache[(off, n)]
        try:
            box = BS.xbox_box_at(read, where)
        except Exception:  # (a block half rewritten as it's read)
            box = None
        if box:
            return box, where
    mem = ram.all()
    blocks = BS.xbox_blocks(mem)
    if not blocks:
        return None, None
    return BS.xbox_box(mem), blocks[0]


def keep(root, box):
    """a finished box score into live.json (the newest first), with when it was seen"""
    path = os.path.join(root, *LIVE)
    try:
        with open(path, encoding="utf-8") as f:
            games = json.load(f).get("games", [])
    except (OSError, ValueError):
        games = []
    box = dict(box, seen=time.strftime("%Y-%m-%d %H:%M:%S"))
    games = [box] + [g for g in games if g.get("line") != box["line"] or g.get("roster") != box["roster"]]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump({"games": games[:KEEP]}, f)
    os.replace(path + ".part", path)


def finished(box):
    """a game played to the end: nine innings or more on the board (a game quit early is left to League News'
    match against the save, which only a finished game passes)"""
    return box and max(len(box["line"][0]), len(box["line"][1])) >= 9 and any(box["bat"][0]) and any(box["bat"][1])


def same_game(a, b):
    """b is a later look at a's game: the same clubs, and no inning's runs gone down"""
    if a["roster"] != b["roster"]:
        return False
    return all(y >= x for la, lb in zip(a["line"], b["line"]) for x, y in zip(la, lb))


def watch(root, running=lambda: True, every=4.0, say=lambda s: None):
    """Until running() says the game's gone: each `every` seconds, the box score in memory; when one leaves (or
    the game ends with one up), the last seen is kept"""
    ram, where, last = None, None, None
    while running():
        try:
            if ram is None:
                ram = Ram()
            box, where = snapshot(ram, where)
        except OSError:
            if ram:
                ram.close()
            ram, box = None, None
        if box and last is not None and not same_game(last, box) and finished(last):
            try:  # (another game in its place: a simulated day goes by a game at a time, never leaving the screen)
                keep(root, last)
                say("box score kept")
            except OSError:
                pass
        if box:
            last = box
        elif last is not None:
            if finished(last):
                try:
                    keep(root, last)
                    say("box score kept")
                except OSError:
                    pass
            last = None
        time.sleep(every)
    if last is not None and finished(last):
        try:
            keep(root, last)
        except OSError:
            pass
    if ram:
        ram.close()


def main():
    if os.name != "nt":
        print("This reads the running game's memory: Windows only.")
        return 1
    import standings_patcher as P
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    print("Watching MVP05.exe for box scores (Ctrl+C to stop) ...")
    try:
        watch(root, running=lambda: bool(P.find_dolphin_pid()), say=print)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
