"""Other games' soundtracks, from your own discs, for the Music tab: soundtrack(path) finds the songs on a disc image
(PS2 or PC .iso, Xbox .iso, GameCube .iso/.gcm) or an extracted game folder, and track_pcm(path, track) decodes one.

  MVP Baseball 2003-2005, MVP 06-07 NCAA Baseball (every console, and the PC): data/audio/music/*.asf (PC:
      data/audio/cd/music), EA's SCHl streams (easchl.py); the names from the game's text (FEENG.LOC, or 2003's
      ENGLISH.LOC: "EA SPORTS TRAX", then each song's artist, title and album, in menuN's order)
  MLB 06-11 The Show and MLB 2006 (PS2), MLB 08 The Show to The Show 16 (PS3, a game folder or its disc image):
      SNDPS2 (or SNDPS3)/SOUND/MUSIC.SKX, Sony VPK files (skx.py); the archive has no
      names: MLB 06's, 08's, 11's and MLB 2006's PS2 songs are named here by their files (SHOW_SONGS), and any The Show
      disc from MLB 07 to The Show 16 by the game's own jukebox list (its sound banks' <SCRIPT> lines, matched by
      length) or else its soundtrack's list (SOUNDTRACKS); the rest by number

The discs are only read. What the Music tab keeps is your own copy, converted into the music folder.
"""
import os
import re
import struct

import easchl
import skx

# PS2 discs by their boot file (SYSTEM.CNF's BOOT2)
SERIALS = {
    "SLUS_206.50": "MVP Baseball 2003", "SLUS_203.66": "MVP Baseball 2003", "SLUS_208.68": "MVP Baseball 2004",
    "SLUS_211.35": "MVP Baseball 2005", "SLUS_213.67": "MVP 06 NCAA Baseball", "SLUS_215.82": "MVP 07 NCAA Baseball",
    "SCUS_973.47": "MLB 2006", "SCUS_975.00": "MLB 06 The Show", "SCUS_975.56": "MLB 07 The Show",
    "SCUS_975.83": "MLB 08 The Show", "SCUS_976.57": "MLB 11 The Show",
}
IMAGES = (".iso", ".gcm", ".xiso", ".img")
# the MVP games by the artist of their first EA SPORTS TRAX song
BY_FIRST_ARTIST = {"stellastarr*": "MVP Baseball 2004", "...trail of dead": "MVP Baseball 2005",
                   "action action": "MVP 06 NCAA Baseball"}


class DiscError(Exception):
    pass


# ---- reading a disc --------------------------------------------------------------------------------------------

class Disc:
    """a disc image or a game folder: files {path lower-case: (real path, offset, size, path as it is)}"""

    def __init__(self, path):
        self.path = path
        self.files = {}
        self.console = None
        self.title = None
        if os.path.isdir(path):
            for d, _, fs in os.walk(path):
                for f in fs:
                    full = os.path.join(d, f)
                    rel = os.path.relpath(full, path).replace("\\", "/")
                    self.files[rel.lower()] = (full, 0, os.path.getsize(full), rel)
            self.console = ("Xbox" if "default.xbe" in self.files else "PS2" if "system.cnf" in self.files
                            else "PS3" if "ps3_game/param.sfo" in self.files else "PC")
        else:
            with open(path, "rb") as f:
                for kind, scan in (("GameCube", self._gc), ("Xbox", self._xdvdfs), (None, self._iso9660)):
                    if scan(f):
                        self.console = kind
                        break
                else:
                    raise DiscError("that isn't a disc image this reads (a PS2, PC, Xbox or GameCube .iso)")
            if self.console is None:
                self.console = ("PS2" if "system.cnf" in self.files else "PS3" if "ps3_game/param.sfo" in self.files
                                else "PC")
        self._name()

    def read(self, key, start=0, n=None):
        real, off, size, _ = self.files[key]
        n = size - start if n is None else min(n, size - start)
        with open(real, "rb") as f:
            f.seek(off + start)
            return f.read(max(n, 0))

    def reader(self, key):
        """read(offset, n) within one file"""
        return lambda o, n: self.read(key, o, n)

    # (the three layouts, as scan-roms.ps1 reads them)
    def _iso9660(self, f):
        f.seek(16 * 2048)
        pvd = f.read(2048)
        if pvd[1:6] != b"CD001":
            return False
        todo, seen = [(struct.unpack_from("<I", pvd, 158)[0], struct.unpack_from("<I", pvd, 166)[0], "")], set()
        while todo:
            lba, size, prefix = todo.pop()
            if lba in seen or size <= 0:
                continue
            seen.add(lba)
            f.seek(lba * 2048)
            buf = f.read(min(size, 8 << 20))
            p = 0
            while p < len(buf):
                ln = buf[p]
                if ln == 0:
                    p = (p // 2048 + 1) * 2048
                    continue
                if p + 33 > len(buf):
                    break
                nl = buf[p + 32]
                ext, sz, flags = struct.unpack_from("<I", buf, p + 2)[0], struct.unpack_from("<I", buf, p + 10)[0], buf[p + 25]
                name = buf[p + 33:p + 33 + nl]
                if not (nl == 1 and name[0] <= 1):
                    name = name.decode("latin-1").split(";")[0]
                    if flags & 2:
                        todo.append((ext, sz, prefix + name + "/"))
                    else:
                        self.files[(prefix + name).lower()] = (self.path, ext * 2048, sz, prefix + name)
                p += ln
        return True

    def _xdvdfs(self, f):
        for part in (0, 0x18300000, 0xFD90000, 0x2080000):
            f.seek(part + 0x10000)
            vd = f.read(32)
            if vd[:20] != b"MICROSOFT*XBOX*MEDIA":
                continue
            dirs = [(struct.unpack_from("<I", vd, 20)[0], struct.unpack_from("<I", vd, 24)[0], "")]
            while dirs:
                sec, size, prefix = dirs.pop()
                f.seek(part + sec * 2048)
                tab = f.read(min(size, 8 << 20))
                todo, seen = [0], set()
                while todo:
                    o = todo.pop()
                    if o in seen or o + 14 > len(tab):
                        continue
                    seen.add(o)
                    left, right, s2, sz, attr, nl = struct.unpack_from("<HHIIBB", tab, o)
                    if left == 0xFFFF:
                        continue
                    name = tab[o + 14:o + 14 + nl].decode("latin-1")
                    if left:
                        todo.append(left * 4)
                    if right:
                        todo.append(right * 4)
                    if attr & 0x10:
                        if sz:
                            dirs.append((s2, sz, prefix + name + "/"))
                    else:
                        self.files[(prefix + name).lower()] = (self.path, part + s2 * 2048, sz, prefix + name)
            return True
        return False

    def _gc(self, f):
        f.seek(0)
        h = f.read(0x440)
        if len(h) < 0x440 or struct.unpack_from(">I", h, 0x1C)[0] != 0xC2339F3D:
            return False
        fo, fsz = struct.unpack_from(">II", h, 0x424)
        f.seek(fo)
        fst = f.read(fsz)
        n = struct.unpack_from(">I", fst, 8)[0]
        strs = n * 12
        dirs = []
        for i in range(1, n):
            while dirs and i >= dirs[-1][0]:
                dirs.pop()
            e = i * 12
            kind, no = fst[e], int.from_bytes(fst[e + 1:e + 4], "big")
            a, b = struct.unpack_from(">II", fst, e + 4)
            end = fst.find(b"\0", strs + no)
            name = fst[strs + no:end].decode("latin-1")
            if kind == 1:
                dirs.append((b, name + "/"))
            else:
                p = "".join(d[1] for d in dirs) + name
                self.files[p.lower()] = (self.path, a, b, p)
        self.title = h[0x20:0x60].split(b"\0")[0].decode("latin-1").strip()
        return True

    def _name(self):
        """the game's name: a PS2 disc's by its boot file, an Xbox game's from its default.xbe, a GameCube's from its
        header; else the file's or folder's own name"""
        if "system.cnf" in self.files:
            m = re.search(rb"BOOT2\s*=\s*cdrom0:\\?([A-Z]{4}_[0-9]{3}\.[0-9]{2})", self.read("system.cnf", 0, 512))
            if m and m.group(1).decode() in SERIALS:
                self.title = SERIALS[m.group(1).decode()]
        if not self.title and "ps3_game/param.sfo" in self.files:
            self.title = _sfo_title(self.read("ps3_game/param.sfo"))
        if not self.title and "default.xbe" in self.files:
            try:
                x = self.read("default.xbe", 0, 0x2000)
                base, cert = struct.unpack_from("<I", x, 0x104)[0], struct.unpack_from("<I", x, 0x118)[0]
                c = cert - base
                self.title = x[c + 0x0C:c + 0x0C + 80].decode("utf-16-le").split("\0")[0].strip() or None
            except (struct.error, UnicodeDecodeError, ValueError):
                pass
        if not self.title:
            base = os.path.basename(self.path.rstrip("/\\"))
            base = os.path.splitext(base)[0] if os.path.isfile(self.path) else base
            self.title = re.sub(r"[_ ]+", " ", re.sub(r"(?i)_mulleted\d*|\((usa|en.*?|v\d.*?)\)", "", base)).strip()
        self.title = proper_name(self.title)


def _sfo_title(b):
    """a PS3 game's name, from its PARAM.SFO (a key table and a data table; the TITLE key's value)"""
    try:
        if b[:4] != b"\0PSF":
            return None
        keys, data, n = struct.unpack_from("<III", b, 8)
        for i in range(n):
            ko, _, ln, _, do = struct.unpack_from("<HHIII", b, 20 + 16 * i)
            key = b[keys + ko:b.index(b"\0", keys + ko)]
            if key == b"TITLE":
                return b[data + do:data + do + ln].split(b"\0")[0].decode("utf-8", "replace").strip() or None
    except (struct.error, ValueError):
        pass
    return None


def proper_name(name):
    """a game's name as its PS2 disc gives it, from however a disc, a folder or an image file names it
    ("EA-MVPBaseball2005-Eng-Win2000-Disc2", "MVP06NCAABaseball", "MLB 08 THE SHOW") ; else as it is, tidied"""
    t = re.sub(r"[_\-]+", " ", name.replace("™", "").replace("®", ""))
    t = re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[0-9])(?=[A-Za-z])", " ", t)
    low = t.lower()
    m = re.search(r"mvp\s*(?:baseball)?\s*(20)?(0[3-5])\b", low)
    if m and "ncaa" not in low:
        return f"MVP Baseball 20{m.group(2)}"
    m = re.search(r"mvp\s*(0[67])", low)
    if m:
        return f"MVP {m.group(1)} NCAA Baseball"
    m = re.search(r"mlb\s*the\s*show\s*(\d{2})\b", low)  # (from MLB The Show 16 on)
    if m:
        return f"MLB The Show {m.group(1)}"
    m = re.search(r"mlb\s*(\d{2})\s*(the\s*show)?", low)
    if m and m.group(2):
        return f"MLB {m.group(1)} The Show"
    m = re.search(r"mlb\s*(\d{2})\s*the\s*show", low)
    if m:
        return f"MLB {m.group(1)} The Show"
    if re.search(r"mlb\s*2006", low):
        return "MLB 2006"
    return re.sub(r"\s+", " ", t).strip()


# ---- the songs on it -------------------------------------------------------------------------------------------

_MUSIC = re.compile(r"(^|/)audio/(cd/)?music/([^/]+)\.asf$")

# MLB The Show's songs, by their place in MUSIC.SKX (from 0): the archive has no names, but the game's menu program
# (FE.REL) lists each song's artist, title, album and length, and the lengths match these files to within a second
# or two. MLB 06's are in the order of its list (by artist), Motion City Soundtrack's added at the end; the other
# files there are the same songs again at half the sample rate (HIDE), then short cues. MLB 2006's are in no order:
# where songs are about as long as each other, the file is named with each it could be (play it to tell)
SHOW_SONGS = {
    "MLB 06 The Show": {
        1: ("Going Through Changes", "Army of Me", ""), 2: ("Prototype", "City Sleeps", ""),
        3: ("Winston", "Crimson Crowbar", "MLB '06 The Show Exclusive"), 4: ("Back Again", "Dilated Peoples", "20/20"),
        5: ("Gotta Reason", "Hard-Fi", "Stars Of CCTV"), 6: ("Heat It Up", "MIDI Mafia & T-Reps", ""),
        7: ("Going for Adds", "Moving Units", "Dangerous Dreams"), 8: ("Of a Revolution", "O.A.R.", ""),
        9: ("Hands Together", "Scratch Track", "The Simple"),
        10: ("The Comeback (Ratatat Remix)", "Shout Out Louds", "Howl Howl Gaff Gaff"),
        11: ("Low Rider", "Stab The Matador", ""),
        12: ("We Don't Care Anymore", "Story Of the Year", "In The Wake Of Determination"),
        13: ("10 AM Automatic", "The Black Keys", "Rubber Factory"), 14: ("Smoke of the Crowd", "Transfer", "Transfer EP"),
        15: ("Night On Fire", "VHS or BETA", ""),
        170: ("Everything Is Alright", "Motion City Soundtrack", "Commit This To Memory"),
    },
    "MLB 2006": {
        102: ("Still Running", "Chevelle", "This Type of Thinking Could Do Us In"),
        103: ("Callin' Out", "Lyrics Born", "Later That Day"), 104: ("Carry On", "Saliva", "Survival of the Sickest"),
        106: ("We Got the Beat", "Talib Kweli", "Beautiful Struggle"),
        108: ("The Ace, The Only", "Atlas Plug", "2 Days or Die"), 109: ("Listening", "The Used", "In Love & Death"),
        111: ("It's Happening", "White Light Motorcade", "Thank You Goodnight"),
        113: ("Get Your Boogie On", "Young M.C.", "Young Man Moving"),
        114: ("Bring Me Down", "Pillar", "Where Do We Go From Here"),
        115: ("Adding to the Noise", "Switchfoot", "Beautiful Letdown"), 117: ("No Way Out", "Theory of a Dead Man", "Gasoline"),
        105: ("Track 106", "Papa Roach, Acceptance or The High Speed Scene?", ""),
        107: ("Track 108", "Papa Roach, Acceptance or The High Speed Scene?", ""),
        112: ("Track 113", "Papa Roach, Acceptance or The High Speed Scene?", ""),
        110: ("Track 111", "Bootsy & Friends or Thousand Foot Krutch?", ""),
        116: ("Track 117", "Thousand Foot Krutch or Bootsy & Friends?", ""),
    },
}
SHOW_SONGS["MLB 08 The Show"] = {  # (by artist, as MLB 06's: "Blitzkrieg Bop" 2:12 is 281's 2:12, "Jailbreak",
    # "Low Rider" and "I'm Bad, I'm Nationwide" match theirs too)
    274: ("Award Tour", "A Tribe Called Quest", ""), 275: ("Suspicious Character", "The Blood Arm", ""),
    276: ("The Fallen (Remixed by Justice)", "Franz Ferdinand", ""), 277: ("My Best Fiend", "Hot Hot Heat", ""),
    278: ("Out of Control (State of Emotion) (XXXChange Remix)", "Kenna", ""), 279: ("Sweep The Leg", "No More Kings", ""),
    280: ("In the Fade", "Queens of the Stone Age", ""), 281: ("Blitzkrieg Bop", "Ramones", ""),
    282: ("Jailbreak", "Thin Lizzy", ""), 283: ("Low Rider", "War", ""), 284: ("I'm Bad, I'm Nationwide", "ZZ Top", ""),
}
SHOW_SONGS["MLB 11 The Show"] = {  # (by artist; it has one long file more than songs, 221, 6:11)
    214: ("Beautiful Disaster", "311", ""), 215: ("100%", "Big Pun", ""), 216: ("Go Outside", "Cults", ""),
    217: ("Free Ride", "Edgar Winter Group", ""), 218: ("New York City Moves to the Sound of L.A.", "Funeral Party", ""),
    219: ("I've Got Friends", "Manchester Orchestra", ""),
    220: ("Congratulations (Erol Alkan Remix)", "MGMT", ""), 221: ("Track 222", "MGMT's remix, or another track?", ""),
    222: ("Little Secrets", "Passion Pit", ""), 223: ("Wild Ones", "The Rassle", ""), 224: ("Let's Go", "The Scissors", ""),
    225: ("Fader (Adam Freeland Remix)", "The Temper Trap", ""),
}
SHOW_HIDE = {"MLB 06 The Show": set(range(16, 31)) | {171}}

# Every The Show soundtrack, (title, artist), in the order the game keeps them: for a disc without a table above (a
# PS3 disc, another region, a game not checked), its run of full-length songs in MUSIC.SKX (the files of 100 seconds
# or more, one after another) is named in this order when it's as long as the list. MLB 07's order is its credits'
# ("The" bands under T): its 19 songs are files 244-262 on the PS2, and My Chemical Romance (3:57) and Wolfmother
# (4:40) land on theirs. MLB 09, 10 and 12 are by artist as published, not yet checked against a disc.
SOUNDTRACKS = {
    "MLB 07 The Show": [
        ("Hang 'Em High", "A Static Lullaby"), ("This Could Be Anywhere In The World", "Alexisonfire"),
        ("Anti-Saint", "Chevelle"), ("All Better Now", "Earl Greyhound"), ("Feeding Frenzy", "Early Man"),
        ("Gravity", "Embassy"), ("Carpal Tunnel Of Love", "Fall Out Boy"), ("Nightmare", "Halifax"),
        ("Put Your Money Where Your Mouth Is", "Jet"), ("Loud As War", "Maxeen"),
        ("This Is How I Disappear", "My Chemical Romance"), ("Caught In A Rundown", "Over It"),
        ("Loud Pipes", "Ratatat"), ("Oh! Gravity", "Switchfoot"), ("Black Hearts", "Test Your Reflex"),
        ("What You Heard", "The Checks"), ("Red, Orange, Yellow", "The Photo Atlas"),
        ("Joker And The Thief", "Wolfmother"), ("Yeah Yeah (Stomp the Bleachers)", "Wylde Bunch")],
    "MLB 08 The Show": [(t, a) for t, a, _ in SHOW_SONGS["MLB 08 The Show"].values()],
    "MLB 09 The Show": [
        ("Two Ways Out", "Darker My Love"), ("Wannabe in L.A.", "Eagles of Death Metal"), ("Work", "Hockey"),
        ("Never Miss a Beat", "Kaiser Chiefs"), ("El Barrio Boricua", "MING"), ("Shine On Me", "Night Horse"),
        ("Collapse (Post-Amerika)", "Rise Against"), ("Don't You Evah", "Spoon"), ("Man Up", "The Blue Van"),
        ("Everything You're Breathing For", "The Parlor Mob"), ("Rooibos", "The Stills"),
        ("Golden Age", "TV on the Radio"), ("Safe to Say", "Valencia"), ("Methadone Mambo", "Zodiac Death Valley")],
    "MLB 10 The Show": [
        ("I Know What I Am", "Band of Skulls"), ("Swollen and Halo", "Baroness"),
        ("All In (Feat. Gift of Gab & Pigeon John)", "The Grouch & Eligh"), ("Come Down Halo", "Night Horse"),
        ("Your Blood Is Mine", "Scarlet Symphony"), ("It's Nice to Know You Work Alone", "Silversun Pickups"),
        ("The Proposition", "The Budos Band"), ("How You Like Me Now (Beats Mix)", "The Heavy"),
        ("Haunt My Mind", "The New Regime"), ("Babel On", "The Soundtrack of Our Lives"), ("Rules", "We Are Scientists"),
        ("Look Alive!", "Zodiac Death Valley")],
    "MLB 11 The Show": [(t, a) for k, (t, a, _) in sorted(SHOW_SONGS["MLB 11 The Show"].items()) if k != 221],
    "MLB 12 The Show": [
        ("She's Enough", "Atmosphere"), ("Devil Is a Lady", "The Chain Gang of 1974"), ("No Love", "Hooray for Earth"),
        ("U Got the Look", "JEFF the Brotherhood"), ("New Lands", "Justice"), ("Gold on the Ceiling", "The Black Keys"),
        ("Struck Dumb", "The Futureheads"), ("Zed and Two Naughts", "The Mars Volta"), ("Into the Sun", "The Parlor Mob"),
        ("Learn My Lesson", "The Sheepdogs")],
    "MLB 13 The Show": [
        ("Rips Like a Motor", "A Good Fight"), ("Someone Anyone", "Anberlin"),
        ("Mama Told Me (feat. Kelly Rowland)", "Big Boi"), ("Heart's All Gone", "Blink-182"),
        ("Shuffle", "Bombay Bicycle Club"), ("Not Messin'", "Dispatch"), ("Spooky Action at a Distance", "Fenix TX"),
        ("Radioactive", "Imagine Dragons"), ("Non-State Actor", "Soundgarden"), ("Slowly, Slowly", "The Mowgli's"),
        ("Doom and Gloom", "The Rolling Stones"), ("World on Fire", "The Royal Concept"), ("Rootless", "Youngblood Hawke"),
        ("I Gotsta Get Paid", "ZZ Top")],
    "MLB 14 The Show": [
        ("Can You Do This", "Aloe Blacc"), ("Asleep at the Wheel", "Band of Skulls"), ("Dangerous", "Big Data"),
        ("The Hipster", "Black Joe Lewis"), ("Rival", "Black Rebel Motorcycle Club"),
        ("Holding on for Life", "Broken Bells"), ("On Top", "Flume"), ("Slumville Sunrise", "Jake Bugg"),
        ("Fire and Brimstone", "Link Wray"), ("Ain't No Future In Yo' Frontin'", "MC Breed"),
        ("This is a Game", "Nick Waterhouse"), ("Gold", "Sir Sly"), ("Creepin' Jenny", "The Pack A.D.")],
    "MLB 15 The Show": [
        ("A Taste of Silver", "Until the Ribbon Breaks"), ("Attack", "Conway"), ("Everything Is Wrong", "Interpol"),
        ("Freedom (feat. Jack Tyson-Charles)", "Lack of Afro"), ("Fresh Static Snow", "Porter Robinson"),
        ("Ingredients", "Stillwater Giants"), ("Love the Lie", "Zodiac Death Valley"),
        ("Nothin' Left", "Death From Above 1979"), ("Rent I Pay", "Spoon"), ("Skye Right (feat. Sharks)", "Harry Fraud")],
    "MLB The Show 16": [
        ("Violent Shiver", "Benjamin Booker"), ("Fell In the Sun", "Big Grams"),
        ("I Feel Love (Every Million Miles)", "The Dead Weather"), ("Got a Woman", "Eagles of Death Metal"),
        ("Classic Man (Remix) (feat. Kendrick Lamar)", "Jidenna"), ("Bad Business", "Little Hurricane"),
        ("We're All In This Together", "Sam Roberts Band"), ("Burial Ground", "Stick Figure"),
        ("Could Have Been Me", "The Struts"), ("Bar, Guitar and a Honky Tonk Crowd", "Whiskey Myers"),
        ("Moaning Lisa Smile", "Wolf Alice")],
}
# (MLB 07's order is its credits'; 08's and 11's are their discs'. The others are sorted the way MLB 07's and MLB
# 13's discs keep theirs: by artist as it's written, "The" bands under T, numbers first. Checked on MLB 13 (PS3):
# Soundgarden comes before The Mowgli's)
_AS_GIVEN = {"MLB 07 The Show", "MLB 08 The Show", "MLB 11 The Show"}


def _artist_order(song):
    return song[1].lower()


for _g, _songs in SOUNDTRACKS.items():
    if _g not in _AS_GIVEN:
        _songs.sort(key=_artist_order)


# The Show's jukebox (MLB 07 on the PS2, at least): its sound banks (SNDPS2/SOUND/*.SWD) carry a "<SCRIPT>" line for
# each licensed song, "artist~title~album~label (year)~m:ss~band~~", in the jukebox's order. The length finds the file.
_SCRIPT = re.compile(rb"<SCRIPT>([^~\x00]{1,80})~([^~\x00]{1,120})~([^~\x00]{0,120})~[^~\x00]{0,120}~(\d{1,2}):(\d\d)~")


def _jukebox(disc):
    """[(artist, title, album, seconds)] from the first sound bank that has them, else []"""
    banks = sorted((k for k in disc.files if k.endswith(".swd") and "sound/" in k), key=lambda k: disc.files[k][2])
    for k in banks:
        out = []
        for m in _SCRIPT.finditer(disc.read(k, 0, 4 << 20)):
            artist, title, album = (x.decode("latin-1").strip() for x in m.groups()[:3])
            out.append((artist, title, album, int(m.group(4)) * 60 + int(m.group(5))))
        if out:
            return out
    return []


def _by_jukebox(songs, es):
    """{file: (title, artist, album)}: each jukebox song on the file as long as it says (to the second, a second or two
    either way), the songs taken in order through the archive; then any left over where only one file fits"""
    fits = lambda e, secs: secs - 1.5 <= e["seconds"] <= secs + 2.5
    out, at, left = {}, 0, []
    for artist, title, album, secs in songs:
        i = next((i for i in range(at, len(es)) if fits(es[i], secs)), None)
        if i is None:
            left.append((artist, title, album, secs))
            continue
        out[i] = (title, artist, album)
        at = i + 1
    for artist, title, album, secs in left:
        free = [i for i, e in enumerate(es) if i not in out and e["seconds"] >= 60 and fits(e, secs)]
        if len(free) == 1:
            out[free[0]] = (title, artist, album)
    return out


def _by_list(title, es):
    """{file: (title, artist, album)} for a game in SOUNDTRACKS: its list over the first run of full-length files (100
    seconds or more, one after another) when they're as many; else {}"""
    songs = SOUNDTRACKS.get(title)
    if not songs:
        return {}
    run, best = [], []
    for i, e in enumerate(es):
        if e["seconds"] >= 100:
            run.append(i)
            continue
        if len(run) > len(best):
            best = run
        run = []
    if len(run) > len(best):
        best = run
    if len(best) != len(songs):
        return {}
    return {i: (t, a, "") for i, (t, a) in zip(best, songs)}


def _credit_like(row):
    """a title, artist and album, not a sentence of the game's text ("You currently have a fielder assigned to...")"""
    title, artist, _ = row
    for v in row[:2]:
        if not v or len(v) > 60 or "\n" in v or "^" in v:
            return False
        if len(v.split()) > 8 or re.search(r"[.!?:]$", v) and len(v.split()) > 3:
            return False
    # (the game's messages talk to you: "You have an injured player in your lineup")
    return not (re.match(r"(?i)you(r)? ", artist) and len(artist.split()) >= 5)


def _credits(disc, count):
    """[(title, artist, album)] for menu1..count from the game's text, or []"""
    for name in ("data/feeng.loc", "feeng.loc", "data/english.loc"):
        if name not in disc.files:
            continue
        try:
            import loc
            s = loc.read(disc.read(name))
        except Exception:
            continue
        at = next((i for i, v in enumerate(s) if "TRAX" in str(v).upper() and len(str(v)) < 40), None)
        if at is None:
            continue
        out = []
        for k in range(count):
            i = at + 1 + 3 * k
            if i + 2 >= len(s) or str(s[i]).strip().lower() in ("jukebox", "track", "song"):
                break
            row = (str(s[i + 1]).strip(), str(s[i]).strip(), str(s[i + 2]).strip())
            if not _credit_like(row):  # (past the list's end: the game's other text, a help line or a message)
                break
            out.append(row)
        if out:
            return out
    return []


def _pretty(stem):
    """a file name as a song's name: MENU3 -> "Song 3", PLAY -> "Main theme", TEXAS_AM -> "Texas Am" """
    m = re.fullmatch(r"(?i)menu(\d+)", stem)
    if m:
        return f"Song {int(m.group(1))}"
    if stem.lower() == "play":
        return "Main theme"
    return stem.replace("_", " ").title()


def soundtrack(path):
    """dict(game, console, tracks): a track is dict(key, title, artist, album, secs, kind ("ea" or "vpk"), file,
    index), in the game's own order: its menu songs first"""
    disc = Disc(path)
    tracks = []
    ea = []
    for key in disc.files:
        m = _MUSIC.search(key)
        if m:
            ea.append((key, disc.files[key][3].rsplit("/", 1)[-1].rsplit(".", 1)[0]))

    def order(kv):
        m = re.fullmatch(r"(?i)menu(\d+)", kv[1])
        return (0, int(m.group(1)), "") if m else (1 if kv[1].lower() == "play" else 2, 0, kv[1].lower())
    ea.sort(key=order)
    menus = sum(1 for _, stem in ea if re.fullmatch(r"(?i)menu\d+", stem))
    names = _credits(disc, menus)
    if names and not re.match(r"(?i)(mvp|mlb) ", disc.title):
        # (a folder or an image named some other way: the game by the first song its text credits)
        disc.title = BY_FIRST_ARTIST.get(names[0][1].lower(), disc.title)
    for i, (key, stem) in enumerate(ea):
        try:
            h = easchl.header(disc.read(key, 0, 256))
            secs = h["samples"] / h["rate"] if h["rate"] else 0
        except (easchl.EAError, IndexError, struct.error):
            continue
        m = re.fullmatch(r"(?i)menu(\d+)", stem)
        k = int(m.group(1)) - 1 if m else -1
        title, artist, album = names[k] if 0 <= k < len(names) else (_pretty(stem), "", "")
        tracks.append(dict(key=f"{disc.console}|{disc.title}|{stem.lower()}", title=title, artist=artist,
                           album=album, secs=round(secs, 1), kind="ea", file=key, index=None))
    for key in sorted(k for k in disc.files if k.endswith("sound/music.skx")):
        try:
            es = skx.entries(disc.reader(key), disc.files[key][2])
        except skx.SkxError:
            continue
        # (the tables are the PS2 discs' places: a PS3 disc of the same game has its own, named by its list)
        known = SHOW_SONGS.get(disc.title, {}) if disc.console == "PS2" else {}
        names = known if known and len(es) > max(known) else {}
        hide = SHOW_HIDE.get(disc.title, set()) if names else set()
        if not names:
            songs = _jukebox(disc)
            names = _by_jukebox(songs, es) if songs else {}
            if len(names) < len(songs) // 2:
                names = {}
        if not names:
            names = _by_list(disc.title, es)
        named, rest = [], []
        for i, e in enumerate(es):
            if i in hide:
                continue
            title, artist, album = names.get(i, (f"Track {i + 1}", "", ""))
            (named if i in names else rest).append(dict(
                key=f"{disc.console}|{disc.title}|skx{i}", title=title, artist=artist, album=album,
                secs=round(e["seconds"], 1), kind="vpk", file=key, index=i, offset=e["offset"], length=e["length"]))
        # (the songs first, by artist; then the rest in the archive's order)
        tracks += sorted(named, key=lambda t: (t["artist"].endswith("?"),
                                               re.sub(r"(?i)^the\s+", "", t["artist"]).lower())) + rest
    if not tracks:
        raise DiscError(f"no songs found on it ({disc.title}, {disc.console}): the Music tab reads MVP Baseball "
                        "2003-2005, MVP 06-07 NCAA Baseball and MLB The Show (PS2 and PS3) discs")
    for t in tracks:
        t["game"] = f"{disc.title} ({disc.console})"
    return dict(game=disc.title, console=disc.console, tracks=tracks, path=path)


_open = {}


def _disc(path):
    """the disc, read once (its file list) for the tracks taken from it one after another"""
    if path not in _open:
        _open.clear()
        _open[path] = Disc(path)
    return _open[path]


def track_pcm(path, track):
    """(int16 samples (n, channels), sample rate) of one track of soundtrack(path)"""
    disc = _disc(path)
    if track["kind"] == "ea":
        return easchl.decode(disc.read(track["file"]))
    return skx.decode(disc.read(track["file"], track["offset"], track["length"]))
