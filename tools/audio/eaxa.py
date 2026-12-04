"""EA's music file format for MVP 2005 (data/audio/music/menu1-9.asf): an "SCHl" stream, Xbox platform, EA-XA R1 ADPCM,
48000 Hz stereo. encode() writes one from 16-bit PCM; decode() reads one back (bit-exact with FFmpeg's adpcm_ea_r1).

The file: SCHl (header: patch tags, among them the sample count, channels, rate and codec), SCCl (the number of data
blocks), SCDl blocks, SCEl (end). A data block: its sample count, each channel's offset, then each channel's two
history samples (little-endian) and 15-byte frames of 28 samples: a byte of predictor (high nibble) and shift (low),
then 14 bytes of 4-bit residuals, high nibble first.
"""
import struct

import numpy as np

RATE = 48000
FRAME = 28
BLOCK = 3192  # (samples a block: 114 frames, as the game's own files mostly have)
COEF = np.array([[0, 0], [240, 0], [460, -208], [392, -220]], np.int64)


def _header(samples, channels=2, rate=RATE):
    tags = b"PT\x07\x00" + b"\x06\x01\x65" + b"\x0b\x01\x02" + b"\xfd"
    tags += b"\x85\x04" + struct.pack(">I", samples)
    tags += b"\x82\x01" + bytes([channels])
    tags += b"\x84\x03" + struct.pack(">I", rate)[1:]
    tags += b"\xa0\x01\x0a" + b"\x8c\x01\x24" + b"\xff"
    tags += b"\x00" * (-(len(tags) + 8) % 4)
    return b"SCHl" + struct.pack("<I", len(tags) + 8) + tags




def encode(pcm, rate=RATE, tick=None):
    """pcm: int16 array (samples, channels) at 48000 Hz -> the .asf file's bytes. tick(fraction done), if given"""
    pcm = np.asarray(pcm, np.int16)
    if pcm.ndim == 1:
        pcm = pcm[:, None]
    n, ch = pcm.shape
    nb = -(-n // BLOCK)
    counts = [BLOCK] * (nb - 1) + [n - BLOCK * (nb - 1)]
    frames = -(-BLOCK // FRAME)
    # every block and channel is a stream of its own, encoded together: pad to whole blocks of whole frames
    total = nb * BLOCK
    src = np.zeros((total + 2, ch), np.int64)
    src[2:2 + n] = pcm
    streams = np.zeros((nb * ch, frames * FRAME), np.int64)
    hist = np.zeros((nb * ch, 2), np.int64)  # (cur, prev) before each block: the true samples there
    for b in range(nb):
        seg = src[2 + b * BLOCK: 2 + b * BLOCK + BLOCK]
        for c in range(ch):
            streams[b * ch + c, :len(seg)] = seg[:, c]
            hist[b * ch + c] = (src[1 + b * BLOCK, c], src[b * BLOCK, c])
    data = _encode(streams, hist, tick)
    out = bytearray(_header(n, ch, rate))
    out += b"SCCl" + struct.pack("<II", 12, nb)
    for b in range(nb):
        nf = -(-counts[b] // FRAME)
        chans = []
        for c in range(ch):
            s = b * ch + c
            body = struct.pack("<hh", int(hist[s, 0]), int(hist[s, 1])) + data[s, :nf * 15].tobytes()
            chans.append(body + b"\x00" * (len(body) & 1))
        offs, o = [], 0
        for body in chans:
            offs.append(o)
            o += len(body)
        payload = struct.pack("<I", counts[b]) + struct.pack("<%dI" % ch, *offs) + b"".join(chans)
        payload += b"\x00" * (-(len(payload) + 8) % 4)
        out += b"SCDl" + struct.pack("<I", len(payload) + 8) + payload
    out += b"SCEl" + struct.pack("<I", 8)
    return bytes(out)


def _encode(x, hist, tick=None):
    """x (S, F*28) int64, hist (S, 2) (cur, prev) -> (S, F*15) uint8: each frame's predictor and shift chosen by
    trying each predictor at the two shifts its open-loop residual suggests, against the decoder's own arithmetic"""
    S, n = x.shape
    F = n // FRAME
    out = np.zeros((S, F * 15), np.uint8)
    cur, prev = hist[:, 0].copy(), hist[:, 1].copy()
    lo, hi = -8, 7
    for f in range(F):
        if tick:
            tick(f / F)
        seg = x[:, f * FRAME:(f + 1) * FRAME]  # (S, 28)
        # open-loop: each predictor's residual on the true samples, for the shift to try
        p1 = np.concatenate([cur[:, None], seg[:, :-1]], 1)
        p2 = np.concatenate([prev[:, None], cur[:, None], seg[:, :-2]], 1)
        best_err = None
        for ci in range(4):
            c1, c2 = COEF[ci]
            res = np.abs(seg * 256 - (p1 * c1 + p2 * c2)).max(1)  # (S,) in 1/256ths
            # step 2^sh (sh = 20 - code, code 0..12): the smallest step whose 7 covers the residual
            need = np.maximum(res / 7.0, 1.0)
            sh0 = np.clip(np.ceil(np.log2(need)).astype(np.int64), 8, 20)
            for dsh in (0, -1):
                sh = np.clip(sh0 + dsh, 8, 20)
                cc, pp = cur.copy(), prev.copy()
                err = np.zeros(S, np.int64)
                nibs = np.zeros((S, FRAME), np.int64)
                half = (1 << sh) >> 1
                for k in range(FRAME):
                    pred = cc * c1 + pp * c2
                    t = seg[:, k] * 256 - pred
                    q = np.clip(np.floor_divide(t + half, 1 << sh), lo, hi)
                    s = np.clip((q << sh) + pred >> 8, -32768, 32767)
                    err += (s - seg[:, k]) ** 2
                    nibs[:, k] = q
                    pp, cc = cc, s
                if best_err is None:
                    best_err, best = err, (np.full(S, ci), sh, nibs, cc, pp)
                else:
                    take = err < best_err
                    best_err = np.where(take, err, best_err)
                    bci, bsh, bn, bc, bp = best
                    best = (np.where(take, ci, bci), np.where(take, sh, bsh), np.where(take[:, None], nibs, bn),
                            np.where(take, cc, bc), np.where(take, pp, bp))
        bci, bsh, bn, cur, prev = best
        o = f * 15
        out[:, o] = (bci << 4 | (20 - bsh)).astype(np.uint8)
        nb_ = (bn & 15).astype(np.uint8)
        out[:, o + 1:o + 15] = nb_[:, 0::2] << 4 | nb_[:, 1::2]
    return out


def resample(x, src, dst=RATE, taps=24, phases=1024, tick=None):
    """x: (samples, channels) at src Hz -> float array at dst Hz: windowed-sinc interpolation (Kaiser window, a
    low-pass at the lower Nyquist), from a table of 1024 phases. About 58 dB clean on a test tone."""
    x = np.asarray(x, np.float64)
    if x.ndim == 1:
        x = x[:, None]
    if src == dst:
        return x
    n_out = int(len(x) * dst // src)
    cut = min(1.0, dst / src)
    ks = np.arange(-taps + 1, taps + 1)  # (the taps around each output sample)
    fr = np.arange(phases + 1) / phases
    d = ks[None, :] - fr[:, None]  # (phase, tap): the distance from the tap
    win = np.kaiser(2 * taps + 1, 8.6)
    table = cut * np.sinc(cut * d) * np.interp(d, np.arange(-taps, taps + 1), win)
    pad = np.concatenate([np.zeros((taps, x.shape[1])), x, np.zeros((taps + 1, x.shape[1]))])
    out = np.empty((n_out, x.shape[1]))
    step = src / dst
    for a in range(0, n_out, 32768):
        if tick:
            tick(a / n_out)
        t = np.arange(a, min(a + 32768, n_out)) * step
        i0 = np.floor(t).astype(np.int64)
        h = table[np.round((t - i0) * phases).astype(np.int64)]  # (n, taps)
        idx = i0[:, None] + ks[None, :] + taps
        for c in range(x.shape[1]):
            out[a:a + len(t), c] = (pad[idx, c] * h).sum(1)
    return out


def from_float(x, peak=0.98):
    """float samples (int16 scale) -> int16, scaled down only if they'd clip"""
    m = np.abs(x).max() if len(x) else 0
    if m > 32767 * peak:
        x = x * (32767 * peak / m)
    return np.round(x).astype(np.int16)


_T = [0, 240, 460, 392, 0, 0, -208, -220]


def decode_fast(data):
    """decode(), with every block decoded at once (numpy): for hearing a converted song"""
    p, ch, blocks = 0, 2, []
    while p + 8 <= len(data):
        tag, sz = data[p:p + 4], struct.unpack("<I", data[p + 4:p + 8])[0]
        if tag == b"SCHl":
            q = data.find(b"\x82\x01", p + 12, p + sz)
            if q > 0:
                ch = data[q + 2]
        elif tag == b"SCDl":
            blocks.append((p + 8, sz - 8))
        if sz < 8:
            break
        p += sz
    if not blocks:
        return np.zeros((0, ch), np.int16)
    d = np.frombuffer(data, np.uint8)
    counts = np.array([struct.unpack("<I", data[a:a + 4])[0] for a, _ in blocks])
    F = int(-(-counts.max() // FRAME))
    S = len(blocks) * ch
    frames = np.zeros((S, F, 15), np.uint8)
    cur = np.zeros(S, np.int64)
    prev = np.zeros(S, np.int64)
    nf = np.zeros(S, np.int64)
    for b, (a, size) in enumerate(blocks):
        offs = struct.unpack("<%dI" % ch, data[a + 4:a + 4 + 4 * ch])
        n = -(-int(counts[b]) // FRAME)
        for c in range(ch):
            q = a + 4 + 4 * ch + offs[c]
            s_ = b * ch + c
            cur[s_], prev[s_] = struct.unpack("<hh", data[q:q + 4])
            k = min(n, (a + size - q - 4) // 15)
            frames[s_, :k] = d[q + 4:q + 4 + 15 * k].reshape(k, 15)
            nf[s_] = k
    T = np.array(_T, np.int64)
    out = np.zeros((S, F * FRAME), np.int64)
    for f in range(F):
        hdr = frames[:, f, 0].astype(np.int64)
        c1, c2, sh = T[hdr >> 4], T[(hdr >> 4) + 4], 20 - (hdr & 15)
        nib = np.zeros((S, FRAME), np.int64)
        nib[:, 0::2] = frames[:, f, 1:] >> 4
        nib[:, 1::2] = frames[:, f, 1:] & 15
        nib = np.where(nib >= 8, nib - 16, nib)
        for k in range(FRAME):
            s_ = np.clip(((nib[:, k] << sh) + cur * c1 + prev * c2) >> 8, -32768, 32767)
            prev, cur = cur, s_
            out[:, f * FRAME + k] = s_
    pcm = []
    for b in range(len(blocks)):
        n = int(counts[b])
        pcm.append(np.stack([out[b * ch + c, :n] for c in range(ch)], 1))
    return np.concatenate(pcm).astype(np.int16)


def decode(data):
    """the .asf file's bytes -> int16 array (samples, channels)"""
    p, ch, blocks = 0, 2, []
    while p + 8 <= len(data):
        tag, sz = data[p:p + 4], struct.unpack("<I", data[p + 4:p + 8])[0]
        if tag == b"SCHl":
            q = data.find(b"\x82\x01", p + 12, p + sz)
            if q > 0:
                ch = data[q + 2]
        elif tag == b"SCDl":
            blocks.append(data[p + 8:p + sz])
        if sz < 8:
            break
        p += sz
    out = []
    for pay in blocks:
        n = struct.unpack("<I", pay[:4])[0]
        offs = struct.unpack("<%dI" % ch, pay[4:4 + 4 * ch])
        blk = np.zeros((n, ch), np.int16)
        for c in range(ch):
            q = 4 + 4 * ch + offs[c]
            cur, prev = struct.unpack("<hh", pay[q:q + 4])
            q += 4
            i = 0
            while i < n:
                b = pay[q]
                q += 1
                c1, c2, sh = _T[b >> 4], _T[(b >> 4) + 4], 20 - (b & 15)
                for k in range(FRAME):
                    if k & 1:
                        nib = byte & 15
                    else:
                        byte = pay[q]
                        q += 1
                        nib = byte >> 4
                    nib -= 16 if nib & 8 else 0
                    s = max(-32768, min(32767, ((nib << sh) + cur * c1 + prev * c2) >> 8))
                    prev, cur = cur, s
                    if i < n:
                        blk[i, c] = s
                    i += 1
        out.append(blk)
    return np.concatenate(out) if out else np.zeros((0, ch), np.int16)
