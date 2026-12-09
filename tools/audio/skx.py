"""MLB The Show's music (PS2: MLB 06-11 The Show and MLB 2006, SNDPS2/SOUND/MUSIC.SKX), read for the Music tab.

The archive ("SKEX", its file count at 0x18; on the PS3, MLB 08 on, "XEKS" and big-endian) is Sony VPK files one after another from 0x800, each on a 0x800
boundary: " KPV", then (little-endian) the bytes of one channel, the data's start (0x800), the interleave of all the
channels together (0x10000: 0x8000 each, as FFmpeg reads it), the sample rate and the channels. The channels take
turns, a chunk each, every channel padded to a whole chunk, so the next file starts at start + channels * (bytes
rounded up to a chunk), on the next 0x800. The
data is PS2 ADPCM (16-byte frames of 28 samples: a byte of filter (high nibble) and shift, a flag byte, 14 bytes of
4-bit residuals, low nibble first). Checked: every file in the first 4 MB of MLB 06, 07, 08, 11 and MLB 2006's
archives, sample for sample against FFmpeg's vpk / adpcm_psx.

  entries(read)        [dict(offset, length, rate, channels, seconds)]: read(offset, n) gives the archive's bytes
  decode(blob)         one file's bytes (from its " KPV") -> (int16 samples (n, channels), sample rate)

MLB 13 The Show on (PS3) keeps XVAG files in the same archive instead: their audio is MP3 frames, handed to audiodec.
"""
import struct

import numpy as np

MAGIC = b" KPV"
XVAG = b"XVAG"
SECTOR = 0x800
_XA = np.array([[0, 0], [60, 0], [115, -52], [98, -55], [122, -60]], np.int64)


class SkxError(Exception):
    pass


def info(head):
    if head[:4] == XVAG:
        return _xvag(head)
    if head[:4] != MAGIC:
        raise SkxError("not a VPK file")
    size, start, inter, rate, ch = struct.unpack_from("<5I", head, 4)
    if not (0 < ch <= 8 and 4000 <= rate <= 96000 and inter and start):
        raise SkxError("this VPK's header doesn't make sense")
    inter //= ch  # (a channel's chunk)
    per = -(-size // inter) * inter
    return dict(size=size, start=start, interleave=inter, rate=rate, channels=ch, length=start + per * ch,
                seconds=size / 16 * 28 / rate)


def entries(read, total=None):
    """the archive's files, in order: [dict(offset, length, rate, channels, seconds)]"""
    head = read(0, 0x20)
    if head[:4] not in (b"SKEX", b"XEKS"):  # (XEKS: the PS3's, its own numbers big-endian; the VPK files the same)
        raise SkxError("not The Show's sound archive (no SKEX header)")
    count = struct.unpack_from("<I" if head[:4] == b"SKEX" else ">I", head, 0x18)[0]
    out, p, misses = [], SECTOR, 0
    while (total is None or p + 0x20 <= total) and len(out) < max(count, 1) + 64 and misses < 4096:
        h = read(p, 0x80)
        if len(h) < 0x20:
            break
        if h[:4] not in (MAGIC, XVAG):  # (not where the last one said: look on, a sector at a time)
            p += SECTOR
            misses += 1
            continue
        try:
            e = info(h)
        except SkxError:
            p += SECTOR
            continue
        misses = 0
        out.append(dict(offset=p, length=e["length"], rate=e["rate"], channels=e["channels"], seconds=e["seconds"]))
        p = (p + e["length"] + SECTOR - 1) // SECTOR * SECTOR
    return out


def _psx(frames):
    """PS2 ADPCM frames (n, 16) of one channel -> int16 samples, as FFmpeg's adpcm_psx: the history is kept
    unclipped, the prediction divided by 64 toward zero, a frame flagged 7 silent. Decoded in segments at once,
    each from where the pass before left the one before it (a wrong start fades within a few frames; three passes
    give the same samples as one in order)"""
    n = len(frames)
    if not n:
        return np.zeros(0, np.int16)
    L = 64
    S = -(-n // L)
    pad = np.zeros((S * L, 16), np.uint8)
    pad[:n] = frames
    fr = pad.reshape(S, L, 16).astype(np.int64)
    filt = np.minimum(fr[:, :, 0] >> 4, 4)
    shift = fr[:, :, 0] & 15
    mute = (fr[:, :, 1] & 7) == 7
    b = fr[:, :, 2:]
    nib = np.empty((S, L, 28), np.int64)
    nib[:, :, 0::2], nib[:, :, 1::2] = b & 15, b >> 4
    nib = np.where(nib >= 8, nib - 16, nib) << 12
    k0, k1 = _XA[filt, 0], _XA[filt, 1]

    def run(s1, s2):
        out = np.zeros((S, L * 28), np.int64)
        for f in range(L):
            for i in range(28):
                pred = s1 * k0[:, f] + s2 * k1[:, f]
                pred = np.where(pred < 0, -((-pred) // 64), pred // 64)
                s = np.where(mute[:, f], 0, (nib[:, f, i] >> shift[:, f]) + pred)
                out[:, f * 28 + i] = s
                s2, s1 = s1, s
        return out

    s1 = np.zeros(S, np.int64)
    s2 = np.zeros(S, np.int64)
    for _ in range(5):
        out = run(s1, s2)
        n1 = np.concatenate([[0], out[:-1, -1]])
        n2 = np.concatenate([[0], out[:-1, -2]])
        if np.array_equal(n1, s1) and np.array_equal(n2, s2):
            break
        s1, s2 = n1, n2
    return np.clip(out.reshape(-1)[:n * 28], -32768, 32767).astype(np.int16)


def _xvag(head):
    """MLB 13 on (PS3): an XVAG file, big-endian, its header's length at 4 and its chunks after 0x10 ("fmat": the
    channels, the codec (8: MPEG, plain MP3 frames), the samples, ..., the rate at 0x14, the data's bytes at 0x18;
    MLB 13's at 0x20)"""
    hlen = struct.unpack_from(">I", head, 4)[0]
    p = head.find(b"fmat", 0x10, min(hlen, len(head)))
    if p > 0 and p + 8 + 0x1C <= len(head):
        ch, codec, samples, _, _, rate, size = struct.unpack_from(">7I", head, p + 8)
        if 0 < ch <= 8 and 4000 <= rate <= 96000 and size:
            return dict(size=size, start=hlen, rate=rate, channels=ch, length=hlen + size, seconds=samples / rate,
                        codec=codec)
    raise SkxError("this XVAG's header doesn't make sense")


def _mp3(blob, e):
    """an XVAG's MP3 frames, decoded as any MP3 (audiodec: Windows' own decoder, or FFmpeg)"""
    if e["codec"] != 8:
        raise SkxError(f"this XVAG's audio is codec {e['codec']}, not MP3: the Music tab can't read it")
    import os
    import tempfile
    import audiodec
    fd, tmp = tempfile.mkstemp(suffix=".mp3")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob[e["start"]:e["start"] + e["size"]])
        return audiodec.decode(tmp)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def decode(blob):
    """one file's bytes (VPK or XVAG) -> (int16 array (samples, channels), sample rate)"""
    if blob[:4] == XVAG:
        return _mp3(blob, _xvag(blob[:0x80]))
    e = info(blob[:0x20])
    ch, inter, size = e["channels"], e["interleave"], e["size"]  # (inter: a channel's chunk)
    data = np.frombuffer(blob, np.uint8)[e["start"]:]
    per = -(-size // inter) * inter
    need = per * ch
    if len(data) < need:
        data = np.concatenate([data, np.zeros(need - len(data), np.uint8)])
    # (chunks of the interleave in turn: channel 0's, channel 1's, ...)
    chunks = data[:need].reshape(-1, ch, inter)
    pcm = []
    for c in range(ch):
        raw = chunks[:, c, :].reshape(-1)[:size // 16 * 16]
        pcm.append(_psx(raw.reshape(-1, 16)))
    m = min(len(x) for x in pcm)
    return np.stack([x[:m] for x in pcm], 1), e["rate"]
