"""Action Replay MAX saves (.max): made-up ones, squeezed here with the same method, read back.
python tools/saves/tests/test_max.py"""
import os
import random
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ps2card as C  # noqa: E402

N, F, CH, Q1, Q2, Q3, Q4 = 4096, 60, 314, 1 << 15, 2 << 15, 3 << 15, 4 << 15


def squeeze(b):
    """LZARI's encoder, as Okumura wrote it, with a plain search for repeats"""
    out, low, high, shifts = [], 0, Q4, 0
    sym, ch, fr, cum = [0] * CH, [0] * (CH + 1), [0] * (CH + 1), [0] * (CH + 1)
    for s in range(CH, 0, -1):
        sym[s - 1], ch[s], fr[s], cum[s - 1] = s, s - 1, 1, cum[s] + 1
    place = [0] * (N + 1)
    for i in range(N, 0, -1):
        place[i - 1] = place[i] + 10000 // (i + 200)

    def bit(v):
        nonlocal shifts
        out.append(v)
        out.extend([1 - v] * shifts)
        shifts = 0

    def put(table, s):
        nonlocal low, high, shifts
        span = high - low
        high, low = low + span * table[s - 1] // table[0], low + span * table[s] // table[0]
        while True:
            if high <= Q2:
                bit(0)
            elif low >= Q2:
                bit(1)
                low, high = low - Q2, high - Q2
            elif low >= Q1 and high <= Q3:
                shifts += 1
                low, high = low - Q1, high - Q1
            else:
                return
            low, high = low * 2, high * 2

    def char(c):
        s = sym[c]
        put(cum, s)
        if cum[0] >= 32767:
            t = 0
            for i in range(CH, 0, -1):
                cum[i] = t
                fr[i] = (fr[i] + 1) >> 1
                t += fr[i]
            cum[0] = t
        i = s
        while fr[i] == fr[i - 1]:
            i -= 1
        if i < s:
            a, z = ch[i], ch[s]
            ch[i], ch[s], sym[a], sym[z] = z, a, s, i
        fr[i] += 1
        for k in range(i):
            cum[k] += 1

    p, seen = 0, {}
    while p < len(b):
        at, n = seen.get(b[p:p + 4], -1), 0
        if at >= 0 and 0 < p - at < N - F:
            while n < F and p + n < len(b) and b[at + n] == b[p + n]:
                n += 1
        if n > 2:
            char(255 - 2 + n)
            put(place, p - at)
        else:
            n = 1
            char(b[p])
        for k in range(p, p + n):
            seen[b[k:k + 4]] = k
        p += n
    shifts += 1
    bit(0 if low < Q1 else 1)
    out += [0] * (-len(out) % 8)
    return bytes(int("".join(map(str, out[i:i + 8])), 2) for i in range(0, len(out), 8))


r = random.Random(3)
files = {"icon.sys": bytes(964), "title.ico": bytes(r.randrange(256) for _ in range(3000)),
         "Ps2.sav": bytes(r.choice(b"\x55\xbb\0\1abc") for _ in range(60000)) + b"\x55\xbb" * 4000 + bytes(r.randrange(256) for _ in range(9000))}
arc = bytearray()
for name, d in files.items():
    arc += struct.pack("<I32s", len(d), name.encode()) + d
    arc += bytes((len(arc) + 8 + 15) // 16 * 16 - 8 - len(arc))
packed = squeeze(bytes(arc))
save = C.MAX_MAGIC + bytes(4) + b"BASLUS-21135R".ljust(32, b"\0") + b"MVP".ljust(32, b"\0") + \
    struct.pack("<III", len(packed), len(files), len(arc)) + packed
assert C.is_max(save) and C.read_max(save) == ("BASLUS-21135R", files)
assert C.max_to_psu(save) == C.to_psu("BASLUS-21135R", files)
for cut in (save[:0x50], save[:len(save) // 2], C.MAX_MAGIC + bytes(200)):
    try:
        C.read_max(cut)
        raise SystemExit("a damaged .max was read")
    except C.CardError:
        pass
print("ok")
