"""Dynasty games played in MVP 06 (src/game/play06.cpp, docs/DYNASTY-06.md): which MVP06-Plus, kept in mvp06/folder.txt
where the game reads it. No file, or an empty one: they're played here."""
import os

LAUNCHER = "MVP06-Plus-Launcher.exe"
MOD = ("mods", "MLB teams", "data", "database", "heads.bin")


def _file(root):
    return os.path.join(root, "mvp06", "folder.txt")


def folder(root):
    try:
        with open(_file(root), encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, UnicodeDecodeError):
        return ""


def problem(there):
    """why games can't be played with that MVP06-Plus, or None"""
    if not there or not os.path.isfile(os.path.join(there, "MVP06.exe")):
        return "That isn't an MVP06-Plus folder: MVP06.exe isn't in it."
    if not os.path.isfile(os.path.join(there, LAUNCHER)):
        return f"{LAUNCHER} isn't in that folder."
    if not os.path.isfile(os.path.join(there, "assets", "default.xbe")):
        return "MVP 06 isn't installed there yet."
    if not os.path.isfile(os.path.join(there, *MOD)):
        return "Make the mod MLB teams there first: MVP06-Plus-Launcher, Mods."
    return None


def set_folder(root, there):
    """on, with that MVP06-Plus; off with ''"""
    os.makedirs(os.path.dirname(_file(root)), exist_ok=True)
    with open(_file(root) + ".new", "w", encoding="utf-8") as f:
        f.write(there)
    os.replace(_file(root) + ".new", _file(root))
