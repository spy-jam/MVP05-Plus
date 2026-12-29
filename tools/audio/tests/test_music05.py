"""The Music tab's list for the game (music05.py), on made-up songs and text.

  python3 test_music05.py
"""
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..")]
import music05 as M  # noqa: E402


def text_file():
    """a .loc file with made-up names where the game's are"""
    s = [""] * (M.TRAX + 1 + 3 * M.SLOTS + 2)
    s[M.TRAX] = "EA SPORTS\u2122 TRAX"
    for k in range(M.SLOTS):
        s[M.TRAX + 1 + 3 * k:M.TRAX + 4 + 3 * k] = [f"Artist {k}", f"Title {k}", f"Album {k}"]
    head, body, offs = 16 + 4 * len(s), b"", []
    for t in s:
        offs.append(head + len(body))
        body += t.encode("utf-16le") + b"\0" * 2
    n = head + len(body)
    pad = -n % 4
    return (b"LOCH" + struct.pack("<II", 12, 12) + b"LOCL" + struct.pack("<III", n + pad, 0, len(s)) +
            struct.pack("<%dI" % len(s), *offs) + body + b"\0" * pad)


class Music(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        data = os.path.join(self.root, "assets", "data")
        os.makedirs(data)
        with open(os.path.join(data, "feeng.loc"), "wb") as f:
            f.write(text_file())

    def tearDown(self):
        self.tmp.cleanup()

    def songs(self, n):
        st = M.read(self.root)
        st["songs"] = [{"id": f"s{i}", "file": f"s{i}.asf", "title": f"T{i}", "artist": f"A{i}", "album": f"L{i}",
                        "source": f"f{i}.mp3", "secs": 9, "slot": i % 3} for i in range(n)]
        return st

    def lines(self):
        with open(os.path.join(self.root, "music", "music.txt"), encoding="utf-8") as f:
            return [x.split(" | ") for x in f.read().splitlines() if not x.startswith("#")]

    def test_a_row_each(self):
        st = self.songs(30)
        st["songs"][4]["on"] = False
        st["originals"][0] = False
        M.write(self.root, st)
        rows = self.lines()
        self.assertEqual(len(rows), 29 + 8)
        self.assertEqual([r[3] for r in rows[:5]], ["T0", "T1", "T2", "T3", "T5"])
        self.assertTrue(rows[29][1].endswith("menu2.asf"))
        self.assertEqual(rows[29][2:], ["Artist 1", "Title 1", "Album 1"])

    def test_most(self):
        M.write(self.root, self.songs(M.MOST + 20))
        self.assertEqual(len(self.lines()), M.MOST)

    def test_as_the_game_is(self):
        M.write(self.root, self.songs(2))
        M.write(self.root, self.songs(0))
        self.assertFalse(os.path.exists(os.path.join(self.root, "music", "music.txt")))

    def test_names_the_game_can_show(self):
        self.assertEqual(M.clean("Beyonc\u00e9 |  D\u00e9j\u00e0 Vu\u2019s \u201cX\u201d"), "Beyonce / Deja Vu's \"X\"")
        st = self.songs(1)
        st["songs"][0]["title"] = ""
        M.write(self.root, st)
        self.assertEqual(self.lines()[0][3], "f0.mp3")

    def test_unticked_is_forgotten_as_off(self):
        st = self.songs(3)
        M.write(self.root, st)
        off = os.path.join(self.root, "music", "off.txt")
        with open(off, "w", encoding="utf-8") as f:
            f.write("# off\ns0.asf\ns1.asf\n")
        st["songs"][1]["on"] = False
        M.write(self.root, st)
        with open(off, encoding="utf-8") as f:
            self.assertEqual(f.read(), "# off\ns0.asf\n")


if __name__ == "__main__":
    unittest.main()
