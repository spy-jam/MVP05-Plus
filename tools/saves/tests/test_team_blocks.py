"""Finding the 126 teams' blocks in a roster by their count of players, when a season mod changed the bytes they're
usually found by. Made up, no save needed.   python tools/saves/tests/test_team_blocks.py"""
import os
import random
import re
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mvp05", "lib"))
import rosterblock as R  # noqa: E402

for be in (False, True):
    e, r = ">" if be else "<", random.Random(5)
    sig = re.compile(rb"(?s).{10}\xbb\x55" if be else rb"(?s).{10}\x55\xbb")
    for modded in (False, True):
        d, starts = bytearray(100), []
        for _ in range(126):
            starts.append(len(d))
            other = r.sample(range(4), 2) if modded else ()
            for k in range(4):
                d += bytes(10) + struct.pack(e + "H", 0xBB00 | (r.choice((1, 7)) if k in other else 0x55)) + bytes(36)
            n = r.randrange(25, 41)
            d += bytes(100) + struct.pack(e + "II", n, 0) + b"".join(struct.pack(e + "I", 0xBB55) for _ in range(n)) + bytes(110)
        assert R.starts_by_count(bytes(d), 0, len(d), be) == starts
        assert R.block_starts(bytes(d), sig, 0, len(d), be) == starts
print("ok")
