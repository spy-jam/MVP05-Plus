"""What to say when the game stops by itself or closes as soon as it opened (the Launch button's watch): the Launcher
stays open for it, with the log a click away."""
import glob
import os

SOON = 12  # seconds: less than this and it closed as soon as it opened
WHY = {0xC0000135: "Windows can't find a file it needs. Install the game again (Add or change button art, or reinstall).",
       0xC000007B: "One of its files is damaged. Install the game again (Add or change button art, or reinstall).",
       0xC0000142: "Windows couldn't start one of its files. Restart your PC and try again.",
       0xC0000022: "Windows or your antivirus blocked it. Allow the game's folder there and try again.",
       0xC0000906: "Your antivirus blocked it. Allow the game's folder there and try again.",
       0xC000012D: "Windows ran out of memory."}


def newest(pattern, since):
    """the newest file matching, changed after since (a time.time(), less 2 s: some disks keep only even seconds)"""
    found = []
    for p in glob.glob(pattern):
        try:
            found.append((os.path.getmtime(p), p))
        except OSError:
            pass
    return max(found)[1] if found and max(found)[0] >= since - 2 else None


def last_line(log):
    try:
        with open(log, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 4096))
            lines = f.read().decode("utf-8", "replace").strip().splitlines()
        return lines[-1] if lines else ""
    except OSError:
        return ""


def started_badly(e, exe):
    """The Launch button's words for an exe Windows wouldn't start (an OSError)"""
    name = os.path.basename(exe)
    if not os.path.isfile(exe):
        return f"{name} is missing. Your antivirus may have removed it: allow the game's folder there, then install again."
    if getattr(e, "winerror", None) in (5, 225, 226, 1260):  # (access denied, a virus found, blocked by policy)
        return f"Windows or your antivirus blocked {name}. Allow the game's folder there and try again."
    return f"{name} wouldn't start: {e}"


def after(root, game, code, seconds, since):
    """(words, its log or None) when the game ended in a way to mention, else None. game: "MVP05"; code: how its process
    ended; since: when it was started (time.time())."""
    log = newest(os.path.join(root, "logs", game.lower() + "*.log"), since)
    dump = newest(os.path.join(root, "CrashDumps", "*.dmp"), since)
    title = f"MVP {game[-2:]}"
    code &= 0xFFFFFFFF
    # (the game writes "Exit (0)" last when it's closed the normal way, whatever its process says)
    closed = " Exit (0)" in (last_line(log) if log else "")
    if not dump and closed:
        if seconds >= SOON:
            return None
        return f"{title} closed after {max(1, round(seconds))} second{'' if round(seconds) <= 1 else 's'}.", log
    if not dump and not code and log:  # (another copy carried on, or Windows was shutting down)
        return None if seconds >= SOON else (f"{title} closed as soon as it opened.", log)
    if not log:
        return f"{title} didn't open. " + WHY.get(code, "Windows or your antivirus may have blocked it."), None
    when = "as soon as it opened" if seconds < SOON else "unexpectedly"
    return f"{title} stopped {when}. " + WHY.get(code, "The log may say why."), log
