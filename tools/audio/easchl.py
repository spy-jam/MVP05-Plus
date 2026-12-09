"""EA's "SCHl" audio streams from the other EA baseball games (MVP Baseball 2003-2005 and MVP NCAA 06-07, on the
GameCube, PS2, Xbox and PC), read for the Music tab: decode(data) -> (int16 samples (n, channels), sample rate).

The file: SCHl (a "PT" header of tagged values: 0x80 version, 0x82 channels, 0x83/0xA0 codec, 0x84 sample rate,
0x85 sample count; the platform in the byte after "PT": 0 PC, 5 PS2, 6 GameCube, 7 Xbox), SCCl, SCDl data blocks,
SCEl. Every one of these games is EA-XA ADPCM (28 samples a 15-byte frame: a byte of predictor and shift, then 14
bytes of 4-bit residuals), in one of three block layouts (checked on each game's menu1.asf against FFmpeg's
adpcm_ea_r1 / adpcm_ea_r2, and the GameCube's against the same song's PS2 and Xbox copies):
  R1  version 0-2 (MVP 2003-2005, every console): a block's sample count and each channel's offset, then each
      channel's two starting samples and its frames; every block stands alone
  R2  version 3 (MVP 06 and 07 NCAA): the same, without the starting samples (each channel carries on from the
      block before), and a frame may be 0xEE: two starting samples and 28 plain 16-bit samples, big-endian
  the GameCube's: R1 with its counts, offsets and starting samples big-endian
"""
import struct

import numpy as np

FRAME = 28
_T = np.array([0, 240, 460, 392, 0, 0, -208, -220], np.int64)
PLATFORMS = {0: "PC", 5: "PS2", 6: "GameCube", 7: "Xbox"}


class EAError(Exception):
    pass


def header(data):
    """dict(platform, version, channels, rate, samples, codec) from the SCHl header"""
    if data[:4] != b"SCHl":
        raise EAError("not an EA audio stream (no SCHl header)")
    size = struct.unpack("<I", data[4:8])[0]
    pt = data.find(b"PT", 8, size)
    if pt < 0:
        raise EAError("the stream's header has no PT tags")
    v, p = {}, pt + 4
    while p < size:
        tag = data[p]
        p += 1
        if tag == 0xFF:
            break
        if tag in (0xFC, 0xFD, 0xFE):
            continue
        n = data[p]
        p += 1
        v.setdefault(tag, int.from_bytes(data[p:p + n], "big"))
        p += n
    plat = data[pt + 2]
    return dict(platform=plat, version=v.get(0x80, 0), channels=v.get(0x82, 1),
                rate=v.get(0x84, 22050), samples=v.get(0x85, 0), codec=v.get(0xA0, v.get(0x83, 0)))


def blocks(data):
    """[(payload start, payload length)] of the SCDl blocks"""
    out, p = [], 0
    while p + 8 <= len(data):
        tag, sz = data[p:p + 4], struct.unpack("<I", data[p + 4:p + 8])[0]
        if sz < 8:
            break
        if tag == b"SCDl":
            out.append((p + 8, min(sz - 8, len(data) - p - 8)))
        elif tag == b"SCEl":
            break
        p += sz
    return out


def decode(data):
    """the stream's bytes -> (int16 array (samples, channels), sample rate)"""
    h = header(data)
    ch, big = h["channels"], h["platform"] == 6
    carry = h["version"] >= 3  # (R2: no starting samples in a block)
    u32 = ">I" if big else "<I"
    i16 = ">h" if big else "<h"
    d = np.frombuffer(data, np.uint8)
    rows = []  # (block, channel, sample count, its frames' offsets, its starting samples or None)
    for a, size in blocks(data):
        if size < 4 + 4 * ch:
            break
        n = struct.unpack(u32, data[a:a + 4])[0]
        if not 0 < n < 1 << 20:
            continue
        for c in range(ch):
            q = a + 4 + 4 * ch + struct.unpack(u32, data[a + 4 + 4 * c:a + 8 + 4 * c])[0]
            start = None
            if not carry:
                if q + 4 > a + size:
                    continue
                start = (struct.unpack(i16, data[q:q + 2])[0], struct.unpack(i16, data[q + 2:q + 4])[0])
                q += 4
            offs = []
            for _ in range(-(-n // FRAME)):
                if q + 15 > a + size:
                    break
                offs.append(q)
                q += 61 if data[q] == 0xEE and carry else 15
            rows.append((len(rows) // ch, c, n, offs, start))
    if not rows:
        return np.zeros((0, ch), np.int16), h["rate"]
    S, F = len(rows), max(len(r[3]) for r in rows) or 1
    off = np.zeros((S, F), np.int64)
    valid = np.zeros((S, F), bool)
    for s, r in enumerate(rows):
        off[s, :len(r[3])] = r[3]
        valid[s, :len(r[3])] = True
    hdr = np.where(valid, d[off], 0).astype(np.int64)
    raw = (hdr == 0xEE) & carry
    # the residuals of every frame: (S, F, 28), sign-extended
    idx = off[:, :, None] + 1 + np.arange(14)[None, None, :]
    byt = np.where(valid[:, :, None], d[np.minimum(idx, len(d) - 1)], 0).astype(np.int64)
    nib = np.empty((S, F, FRAME), np.int64)
    nib[:, :, 0::2], nib[:, :, 1::2] = byt >> 4, byt & 15
    nib = np.where(nib >= 8, nib - 16, nib)
    shift = 20 - (hdr & 15)
    c1, c2 = _T[(hdr >> 4) & 3], _T[((hdr >> 4) & 3) + 4]

    def be16(o):
        o = np.minimum(o, len(d) - 2)
        v = (d[o].astype(np.int64) << 8) | d[o + 1]
        return np.where(v >= 32768, v - 65536, v)

    if carry:  # (an EE frame's two starting samples and its 28 plain ones)
        rh1, rh2 = be16(off + 1), be16(off + 3)
        rawpcm = be16(off[:, :, None] + 5 + 2 * np.arange(FRAME)[None, None, :])

    def run(cur, prev):
        out = np.zeros((S, F * FRAME), np.int64)
        for f in range(F):
            r_ = raw[:, f]
            if r_.any():
                cur, prev = np.where(r_, rh1[:, f], cur), np.where(r_, rh2[:, f], prev)
            for k in range(FRAME):
                s_ = np.clip(((nib[:, f, k] << shift[:, f]) + cur * c1[:, f] + prev * c2[:, f]) >> 8, -32768, 32767)
                if r_.any():
                    out[:, f * FRAME + k] = np.where(r_, rawpcm[:, f, k], s_)
                    s_ = np.where(r_, cur, s_)
                    nxt_prev = np.where(r_, prev, cur)
                else:
                    out[:, f * FRAME + k] = s_
                    nxt_prev = cur
                prev, cur = nxt_prev, s_
            # (frames past a row's end change nothing that's kept)
        return out, cur, prev

    if not carry:
        cur = np.array([r[4][0] for r in rows], np.int64)
        prev = np.array([r[4][1] for r in rows], np.int64)
        out, _, _ = run(cur, prev)
    else:
        # R2: each block starts where the one before it ended (channel by channel). Every block is decoded at
        # once, from the end of the pass before; a wrong start fades out within a few frames, so three passes give
        # the same samples as decoding them in order
        ends = [None] * S
        cur, prev = np.zeros(S, np.int64), np.zeros(S, np.int64)
        for _ in range(4):
            out, _, _ = run(cur, prev)
            ncur, nprev = cur.copy(), prev.copy()
            for s, r in enumerate(rows):
                k = len(r[3]) * FRAME  # (the row's last two samples, as its own decoding left them)
                last = s - ch
                if last >= 0 and rows[last][1] == r[1]:
                    m = len(rows[last][3]) * FRAME
                    lc, lp = _end_state(rows[last], out[last, :m], raw[last], rh1[last], rh2[last])
                    ncur[s], nprev[s] = lc, lp
            if np.array_equal(ncur, cur) and np.array_equal(nprev, prev):
                break
            cur, prev = ncur, nprev
    pcm = []
    for b in range(S // ch):
        n = rows[b * ch][2]
        pcm.append(np.stack([out[b * ch + c, :n] for c in range(ch)], 1))
    pcm = np.concatenate(pcm)
    if h["samples"]:
        pcm = pcm[:h["samples"]]
    return pcm.astype(np.int16), h["rate"]


def _end_state(row, out, raw, rh1, rh2):
    """(cur, prev) after a row's frames: its last two decoded samples, or a closing EE frame's own two"""
    nf = len(row[3])
    if nf and raw[nf - 1]:
        return int(rh1[nf - 1]), int(rh2[nf - 1])
    return int(out[-1]), int(out[-2]) if len(out) > 1 else 0
