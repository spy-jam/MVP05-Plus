"""The Music tab's work: your songs converted for the game's nine music slots, and the list the game reads.

  music\\              beside the exe (the install folder): your songs as the game's .asf files, and
  music\\music.json    the tab's list: {"on": bool, "songs": [song], "originals": [9 bools]}; a song:
                      {id, file, title, artist, album, secs, slot (0 Auto, 1-9 its slot), on, source}; a song from another
                      game's disc also has game ("MVP Baseball 2004 (PS2)", its section) and disc (its track's key)
  music\\music.txt     what the game reads (src/common/music.cpp): a line a song,
                      <slot 1-9 or * (shared)> | <file> | <artist> | <title> | <album>
  music\\feeng.loc     the game's text with room after each song's names, which the game then rewrites per song

Each slot plays a playlist of its own (plan): a song set to a slot goes there, the game's songs that are ticked to
their own, each Auto song to the slot with the fewest; so up to nine songs each keep a Jukebox row, and past nine a
row turns over between its few songs.

As a command: python music05.py song.mp3 menu1.asf (one song converted).
"""
import json
import os
import struct
import sys
import uuid

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audiodec  # noqa: E402
import eaxa  # noqa: E402
import loc  # noqa: E402

SLOTS = 9
TRAX = 3133            # feeng.loc: "EA SPORTS TRAX", then each slot's artist, title and album
ROOM = 60              # characters left for each of them
LOUDNESS = -12.0       # dBFS: the game's songs (menu2.asf's gated RMS, -11.9)
PEAK = 0.97


def music_dir(root):
    return os.path.join(root, "music")


def _assets(root, *parts):
    return os.path.join(root, "assets", "data", *parts)


# ---- the list -------------------------------------------------------------------------------------------------------

def read(root):
    try:
        with open(os.path.join(music_dir(root), "music.json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    if not isinstance(st, dict):
        st = {}
    st.setdefault("on", True)
    if not isinstance(st.get("songs"), list):
        st["songs"] = []
    st["songs"] = [dict({"title": "", "artist": "", "album": "", "source": "", "secs": 0}, **s) for s in st["songs"]
                   if isinstance(s, dict) and s.get("id") and s.get("file")]
    o = st.get("originals")
    st["originals"] = (list(o) + [True] * SLOTS)[:SLOTS] if isinstance(o, list) else [True] * SLOTS
    return st


def write(root, st):
    """the list, and what the game reads from it"""
    os.makedirs(music_dir(root), exist_ok=True)
    tmp = os.path.join(music_dir(root), "music.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, os.path.join(music_dir(root), "music.json"))
    publish(root, st)


# ---- the game's songs -------------------------------------------------------------------------------------------

def _winning(root, rel):
    """the game's file at rel (under assets\\data) as the game gets it: from the first mod that's on and has it, else
    the game's"""
    try:
        import mods as MD
        for name, on in MD.read_list(root):
            if on:
                p = os.path.join(MD.mods_dir(root), name, "data", *rel.split("/"))
                if os.path.isfile(p):
                    return p
    except Exception:  # (the Mods tab's module isn't there: the game's)
        pass
    return _assets(root, *rel.split("/"))


def originals(root):
    """the nine songs: [(title, artist, album, seconds)], from the game's text and its files ("" / 0 where missing)"""
    names = []
    try:
        with open(_winning(root, "feeng.loc"), "rb") as f:
            s = loc.read(f.read())
        names = [(s[TRAX + 2 + 3 * k], s[TRAX + 1 + 3 * k], s[TRAX + 3 + 3 * k]) for k in range(SLOTS)]
    except (OSError, IndexError, ValueError, struct.error):  # (UnicodeDecodeError is a ValueError)
        names = [(f"Song {k + 1}", "", "") for k in range(SLOTS)]
    out = []
    for k in range(SLOTS):
        out.append(names[k] + (seconds(_winning(root, f"audio/music/menu{k + 1}.asf")),))
    return out


def seconds(path):
    """an .asf file's length, from its header's sample count"""
    try:
        with open(path, "rb") as f:
            h = f.read(64)
        q = h.find(b"\x85", 12)
        n = h[q + 1]
        return int.from_bytes(h[q + 2:q + 2 + n], "big") / eaxa.RATE
    except (OSError, IndexError, ValueError):
        return 0


# ---- adding songs ---------------------------------------------------------------------------------------------------

def loudness(x):
    """gain for x (int16 stereo) to sound as loud as the game's songs: its gated RMS to LOUDNESS, kept under PEAK"""
    f = x.astype(np.float64) / 32768
    w = 19200  # (0.4 s)
    n = len(f) // w
    if n == 0:
        return 1.0
    blocks = np.sqrt((f[:n * w].reshape(n, w, -1) ** 2).mean((1, 2)))
    loud = blocks[blocks > 10 ** (-50 / 20)]
    if not len(loud):
        return 1.0
    rms = np.sqrt((loud ** 2).mean())
    gain = 10 ** (LOUDNESS / 20) / rms
    peak = np.abs(f).max()
    return float(min(gain, PEAK / peak)) if peak else float(gain)


def convert(src, dst, progress=None, done=None):
    """src (any audio file) -> dst (the game's .asf) at 48000 Hz, its loudness the game's; -> seconds.
    progress(text) as each step starts, done(fraction 0-1) as it goes"""
    say = progress or (lambda text: None)
    frac = done or (lambda f: None)
    say("Reading")
    frac(0.0)
    x, rate = audiodec.decode(src)
    return convert_pcm(x, rate, dst, progress, done)


def convert_pcm(x, rate, dst, progress=None, done=None):
    """samples (int16 or float, (n, channels)) at rate -> dst (the game's .asf), as convert(): -> seconds"""
    say = progress or (lambda text: None)
    frac = done or (lambda f: None)
    x = audiodec.stereo(x)
    if not len(x):
        raise ValueError("there's no sound in it")
    # (the steps' shares of the time: reading, then resampling if it needs it, then encoding, the longest)
    a, b = (0.1, 0.35) if rate != eaxa.RATE else (0.1, 0.1)
    frac(a)
    say("Converting to 48000 Hz" if rate != eaxa.RATE else "Converting")
    y = eaxa.resample(x, rate, tick=lambda f: frac(a + (b - a) * f)) if rate != eaxa.RATE else x.astype(np.float64)
    y = y * loudness(np.clip(y, -32768, 32767).astype(np.int16))
    y = np.clip(np.round(y), -32768, 32767).astype(np.int16)
    say("Encoding")
    data = eaxa.encode(y, tick=lambda f: frac(b + (0.98 - b) * f))
    tmp = dst + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dst)
    frac(1.0)
    return len(y) / eaxa.RATE


def add(root, st, src, progress=None, done=None):
    """src converted into the music folder and added to the list (Auto, on): -> the song"""
    os.makedirs(music_dir(root), exist_ok=True)
    sid = uuid.uuid4().hex[:10]
    file = sid + ".asf"
    secs = convert(src, os.path.join(music_dir(root), file), progress, done)
    t = audiodec.tags(src)
    song = dict(id=sid, file=file, title=t["title"], artist=t["artist"], album=t["album"], secs=round(secs, 1),
                slot=0, on=True, source=os.path.basename(src))
    st["songs"].append(song)
    return song


def add_track(root, src, track, progress=None, done=None):
    """a song from another game's disc (discmusic.soundtrack(src)'s track) converted into the music folder: -> the
    song for the list (Auto, on), kept under its game ("game": "MVP Baseball 2004 (PS2)")"""
    import discmusic
    os.makedirs(music_dir(root), exist_ok=True)
    (progress or (lambda t: None))("Reading the disc")
    x, rate = discmusic.track_pcm(src, track)
    sid = uuid.uuid4().hex[:10]
    file = sid + ".asf"
    secs = convert_pcm(x, rate, os.path.join(music_dir(root), file), progress, done)
    return dict(id=sid, file=file, title=track["title"], artist=track["artist"], album=track["album"],
                secs=round(secs, 1), slot=0, on=True, source=track["title"], game=track["game"], disc=track["key"])


def remove(root, st, sid):
    for s in list(st["songs"]):
        if s["id"] == sid:
            st["songs"].remove(s)
            try:
                os.remove(os.path.join(music_dir(root), s["file"]))
            except OSError:
                pass


def preview(root, song_or_slot):
    """a .wav of the song as the game will play it (a song dict, or the game's song k 0-8): -> its path"""
    if isinstance(song_or_slot, int):
        src = _winning(root, f"audio/music/menu{song_or_slot + 1}.asf")
    else:
        src = os.path.join(music_dir(root), song_or_slot["file"])
    with open(src, "rb") as f:
        pcm = eaxa.decode_fast(f.read())
    import tempfile
    import wave
    out = os.path.join(tempfile.gettempdir(), "mvp05-music-preview.wav")
    with wave.open(out, "wb") as w:
        w.setnchannels(pcm.shape[1])
        w.setsampwidth(2)
        w.setframerate(eaxa.RATE)
        w.writeframes(pcm.tobytes())
    return out


# ---- what the game reads --------------------------------------------------------------------------------------------

def plan(st):
    """-> [(slot 0-8, song)]: a song is a dict from the list, or ("orig", k) for the game's song k. Each slot keeps a
    playlist of its own: a song set to a slot goes there, the game's songs to their own, and each Auto song to the
    slot with the fewest songs (an empty one first, so up to nine songs each get a row of their own)."""
    lists = [[] for _ in range(SLOTS)]
    mine = [s for s in st["songs"] if s.get("on", True)]
    for s in mine:
        if s.get("slot"):
            lists[s["slot"] - 1].append(s)
    for k in range(SLOTS):
        if st["originals"][k]:
            lists[k].append(("orig", k))
    for s in mine:
        if not s.get("slot"):
            k = min(range(SLOTS), key=lambda j: (len(lists[j]), j))
            lists[k].append(s)
    return [(k, s) for k in range(SLOTS) for s in lists[k]]


def slots_of(st):
    """{song id: the slot 1-9 it plays in} for the songs that are on"""
    return {s["id"]: k + 1 for k, s in plan(st) if isinstance(s, dict)}


def needed(st):
    """whether the game needs the list at all: anything other than the game's songs as they are"""
    return any(s.get("on", True) for s in st["songs"]) or not all(st["originals"])


def publish(root, st):
    """music.txt and the text with room in the music folder for the game; both gone when it doesn't need them"""
    d = music_dir(root)
    txt, text = os.path.join(d, "music.txt"), os.path.join(d, "feeng.loc")
    if not needed(st):
        for p in (txt, text):
            try:
                os.remove(p)
            except OSError:
                pass
        return
    names = originals(root)
    clean = lambda v: " ".join(str(v).replace("|", "/").split())
    lines = ["# written by the Launcher's Music tab: slot (* shared) | file | artist | title | album"]
    for k, s in plan(st):
        where = "*" if k < 0 else str(k + 1)
        if isinstance(s, tuple):
            j = s[1]
            t, a, al, _ = names[j]
            path = os.path.abspath(_winning(root, f"audio/music/menu{j + 1}.asf"))
            lines.append(f"{where} | {path} | {clean(a)} | {clean(t)} | {clean(al)}")
        else:
            lines.append(f"{where} | {s['file']} | {clean(s['artist'])} | {clean(s['title'])} | {clean(s['album'])}")
    with open(txt, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    room = {i: ROOM for i in range(TRAX + 1, TRAX + 1 + 3 * SLOTS)}
    for src in (_winning(root, "feeng.loc"), _assets(root, "feeng.loc")):  # (a mod's that's damaged: the game's)
        try:
            with open(src, "rb") as f:
                data = loc.write(f.read(), {}, room)
            break
        except (ValueError, IndexError, struct.error):
            data = None
    if data is None:
        raise OSError("the game's text (feeng.loc) can't be read")
    with open(text, "wb") as f:
        f.write(data)


def length_text(secs):
    secs = int(round(secs or 0))
    return f"{secs // 60}:{secs % 60:02d}" if secs else ""


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    secs = convert(sys.argv[1], sys.argv[2], print)
    print(f"{sys.argv[2]}: {length_text(secs)}")
