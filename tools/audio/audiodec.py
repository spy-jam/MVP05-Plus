"""Songs read for the Music tab: decode() any audio file to 16-bit PCM, tags() its title, artist and album.

decode: a .wav by Python's own wave module; anything else (mp3, wma, m4a/aac, flac on Windows 10+) through Windows'
Media Foundation (ctypes, nothing to install), or FFmpeg if it's on the PATH (elsewhere, and as a fallback).
tags: ID3v2/ID3v1 (mp3), ASF (wma), Vorbis comments (flac, ogg), MP4 atoms (m4a), RIFF INFO (wav); else the file's
name ("Artist - Title").
"""
import os
import re
import shutil
import struct
import subprocess
import wave

import numpy as np


# ---- decoding -----------------------------------------------------------------------------------------------------

def decode(path):
    """-> (int16 array (samples, channels), rate)"""
    if path.lower().endswith(".wav"):
        try:
            with wave.open(path) as w:
                if w.getsampwidth() == 2:
                    n = 2 * w.getnchannels()
                    raw = w.readframes(w.getnframes())  # (whole samples of it: a file can be cut short)
                    x = np.frombuffer(raw[:len(raw) // n * n], np.int16).reshape(-1, w.getnchannels())
                    return x, w.getframerate()
        except (wave.Error, EOFError):
            pass
    errors = []
    if os.name == "nt":
        try:
            return _mf_decode(path)
        except Exception as e:  # (falls back to FFmpeg)
            errors.append(f"Windows couldn't read it ({e})")
    ff = shutil.which("ffmpeg")
    if ff:
        try:
            raw = subprocess.run([ff, "-v", "error", "-i", path, "-f", "s16le", "-acodec", "pcm_s16le", "-ac", "2", "-"],
                                 capture_output=True, check=True,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            probe = subprocess.run([ff, "-hide_banner", "-i", path], capture_output=True, text=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stderr
            m = re.search(r"Audio:.*?(\d+) Hz", probe)
            return np.frombuffer(raw, np.int16).reshape(-1, 2), int(m.group(1)) if m else 44100
        except (subprocess.CalledProcessError, OSError) as e:
            errors.append(f"FFmpeg couldn't read it ({e})")
    raise ValueError("; ".join(errors) or "this kind of file can't be read here")


def _mf_decode(path):
    """Media Foundation's Source Reader, asked for 16-bit PCM at the file's own rate and channels"""
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_uint16), ("d3", ctypes.c_uint16), ("d4", ctypes.c_ubyte * 8)]

    def guid(s):
        h = s.replace("-", "")
        g = GUID(int(h[0:8], 16), int(h[8:12], 16), int(h[12:16], 16))
        for i in range(8):
            g.d4[i] = int(h[16 + 2 * i:18 + 2 * i], 16)
        return g

    MF_MT_MAJOR_TYPE = guid("48eba18e-f8c9-4687-bf11-0a74c9f96a8f")
    MFMediaType_Audio = guid("73647561-0000-0010-8000-00AA00389B71")
    MF_MT_SUBTYPE = guid("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")
    MFAudioFormat_PCM = guid("00000001-0000-0010-8000-00AA00389B71")
    MF_MT_AUDIO_BITS_PER_SAMPLE = guid("f2deb57f-40fa-4764-aa33-ed4f2d1ff669")
    MF_MT_AUDIO_NUM_CHANNELS = guid("37e48bf5-645e-4c5b-89de-ada9e29b696a")
    MF_MT_AUDIO_SAMPLES_PER_SECOND = guid("5faeeae7-0290-4c31-9e8a-c534f68d9dba")
    FIRST_AUDIO = 0xFFFFFFFD
    ENDOFSTREAM = 0x2

    def call(obj, index, *args, types=()):
        """the COM method at index of obj's vtable; raises on a failed HRESULT"""
        vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(vtbl[index])
        hr = fn(obj, *args)
        if hr < 0:
            raise OSError(f"Media Foundation error 0x{hr & 0xFFFFFFFF:08X}")
        return hr

    def release(obj):
        if obj:
            vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])(obj)

    ole, mfplat, mfread = ctypes.windll.ole32, ctypes.windll.mfplat, ctypes.windll.mfreadwrite
    ole.CoInitializeEx(None, 0)
    hr = mfplat.MFStartup(0x00020070, 0)
    if hr < 0:
        raise OSError(f"Media Foundation didn't start (0x{hr & 0xFFFFFFFF:08X})")
    reader = ctypes.c_void_p()
    mtype = ctypes.c_void_p()
    try:
        mfread.MFCreateSourceReaderFromURL.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        hr = mfread.MFCreateSourceReaderFromURL(os.path.abspath(path), None, ctypes.byref(reader))
        if hr < 0:
            raise OSError(f"not a file Windows can play (0x{hr & 0xFFFFFFFF:08X})")
        P = ctypes.POINTER(GUID)
        # IMFAttributes: SetGUID 24, SetUINT32 21, GetUINT32 7. IMFSourceReader: SetStreamSelection 4,
        # GetCurrentMediaType 6, SetCurrentMediaType 7, ReadSample 9
        call(reader, 4, ctypes.c_uint32(0xFFFFFFFE), ctypes.c_int(0), types=(ctypes.c_uint32, ctypes.c_int))  # all off
        call(reader, 4, ctypes.c_uint32(FIRST_AUDIO), ctypes.c_int(1), types=(ctypes.c_uint32, ctypes.c_int))
        mfplat.MFCreateMediaType(ctypes.byref(mtype))
        call(mtype, 24, ctypes.byref(MF_MT_MAJOR_TYPE), ctypes.byref(MFMediaType_Audio), types=(P, P))
        call(mtype, 24, ctypes.byref(MF_MT_SUBTYPE), ctypes.byref(MFAudioFormat_PCM), types=(P, P))
        call(mtype, 21, ctypes.byref(MF_MT_AUDIO_BITS_PER_SAMPLE), ctypes.c_uint32(16), types=(P, ctypes.c_uint32))
        call(reader, 7, ctypes.c_uint32(FIRST_AUDIO), None, mtype, types=(ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p))
        release(mtype)
        mtype = ctypes.c_void_p()
        call(reader, 6, ctypes.c_uint32(FIRST_AUDIO), ctypes.byref(mtype),
             types=(ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)))
        ch, rate = ctypes.c_uint32(), ctypes.c_uint32()
        call(mtype, 7, ctypes.byref(MF_MT_AUDIO_NUM_CHANNELS), ctypes.byref(ch), types=(P, ctypes.POINTER(ctypes.c_uint32)))
        call(mtype, 7, ctypes.byref(MF_MT_AUDIO_SAMPLES_PER_SECOND), ctypes.byref(rate),
             types=(P, ctypes.POINTER(ctypes.c_uint32)))
        chunks = []
        while True:
            idx, flags, ts = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_longlong()
            sample = ctypes.c_void_p()
            call(reader, 9, ctypes.c_uint32(FIRST_AUDIO), ctypes.c_uint32(0), ctypes.byref(idx), ctypes.byref(flags),
                 ctypes.byref(ts), ctypes.byref(sample),
                 types=(ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32),
                        ctypes.POINTER(ctypes.c_longlong), ctypes.POINTER(ctypes.c_void_p)))
            if sample:
                buf = ctypes.c_void_p()
                # IMFSample: ConvertToContiguousBuffer 41; IMFMediaBuffer: Lock 3, Unlock 4
                call(sample, 41, ctypes.byref(buf), types=(ctypes.POINTER(ctypes.c_void_p),))
                data, maxlen, cur = ctypes.c_void_p(), ctypes.c_uint32(), ctypes.c_uint32()
                call(buf, 3, ctypes.byref(data), ctypes.byref(maxlen), ctypes.byref(cur),
                     types=(ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)))
                chunks.append(ctypes.string_at(data, cur.value))
                call(buf, 4)
                release(buf)
                release(sample)
            if flags.value & ENDOFSTREAM:
                break
        raw = b"".join(chunks)
        n = ch.value or 2
        raw = raw[:len(raw) // (2 * n) * 2 * n]
        return np.frombuffer(raw, np.int16).reshape(-1, n), rate.value or 44100
    finally:
        release(mtype)
        release(reader)
        mfplat.MFShutdown()


def stereo(x):
    """(samples, channels) -> (samples, 2): mono doubled, more than two folded down"""
    if x.shape[1] == 2:
        return x
    if x.shape[1] == 1:
        return np.repeat(x, 2, 1)
    f = x.astype(np.float64)
    left = f[:, 0] + 0.7071 * f[:, 2] if x.shape[1] > 2 else f[:, 0]
    right = f[:, 1] + 0.7071 * f[:, 2] if x.shape[1] > 2 else f[:, 1]
    out = np.stack([left, right], 1)
    return np.clip(out / max(1.0, np.abs(out).max() / 32767), -32768, 32767).astype(np.int16)


# ---- tags -----------------------------------------------------------------------------------------------------------

def tags(path):
    """-> dict(title, artist, album), each "" when the file doesn't say (the name fills title and artist then)"""
    out = {"title": "", "artist": "", "album": ""}
    try:
        with open(path, "rb") as f:
            head = f.read(1 << 20)
            if head[:3] == b"ID3" and len(head) > 10:  # (the names can come after a big picture)
                n = 10 + ((head[6] & 0x7F) << 21 | (head[7] & 0x7F) << 14 | (head[8] & 0x7F) << 7 | (head[9] & 0x7F))
                head += f.read(max(0, min(n, 1 << 25) - len(head)))
            f.seek(0, 2)
            size = f.tell()
            if head[4:8] == b"ftyp" and size > len(head):  # (an .m4a's names can be at its end)
                f.seek(max(len(head), size - (1 << 22)))
                head += f.read()
            f.seek(max(0, size - 128))
            tail = f.read(128)
        for reader in (_id3v2, _asf, _flac, _mp4, _riff):
            try:
                got = reader(head)
            except (struct.error, IndexError, ValueError):  # (damaged, or cut by a big picture: the file's name does)
                got = None
            if got:
                for k, v in got.items():
                    if v and not out[k]:
                        out[k] = v.strip()
        if not out["title"] and tail[:3] == b"TAG":  # ID3v1
            t = lambda a, b: tail[a:b].split(b"\0")[0].decode("latin-1").strip()
            out.update(title=t(3, 33), artist=out["artist"] or t(33, 63), album=out["album"] or t(63, 93))
    except OSError:
        pass
    if not out["title"]:
        name = os.path.splitext(os.path.basename(path))[0]
        name = re.sub(r"^\d+[\s._-]+", "", name)  # ("03 - ...")
        if " - " in name and not out["artist"]:
            out["artist"], out["title"] = [s.strip() for s in name.split(" - ", 1)]
        else:
            out["title"] = name
    return out


def _text(b, enc):
    try:
        if enc == 0:
            s = b.decode("latin-1")
        elif enc == 1:
            s = b.decode("utf-16")
        elif enc == 2:
            s = b.decode("utf-16-be")
        else:
            s = b.decode("utf-8")
    except UnicodeDecodeError:
        s = b.decode("latin-1", "replace")
    return s.split("\0")[0]


def _id3v2(b):
    if b[:3] != b"ID3":
        return None
    ver = b[3]
    size = (b[6] & 0x7F) << 21 | (b[7] & 0x7F) << 14 | (b[8] & 0x7F) << 7 | (b[9] & 0x7F)
    p, end, out = 10, 10 + size, {}
    want = {b"TIT2": "title", b"TPE1": "artist", b"TALB": "album", b"TT2": "title", b"TP1": "artist", b"TAL": "album"}
    while p + 10 <= min(end, len(b)):
        if ver == 2:
            fid, fs, hl = b[p:p + 3], int.from_bytes(b[p + 3:p + 6], "big"), 6
        else:
            fid = b[p:p + 4]
            fs = int.from_bytes(b[p + 4:p + 8], "big")
            if ver == 4:
                fs = (b[p + 4] & 0x7F) << 21 | (b[p + 5] & 0x7F) << 14 | (b[p + 6] & 0x7F) << 7 | (b[p + 7] & 0x7F)
            hl = 10
        if not fid.strip(b"\0") or fs <= 0:
            break
        if fid in want and fs > 1:
            out[want[fid]] = _text(b[p + hl + 1:p + hl + fs], b[p + hl])
        p += hl + fs
    return out


_ASF_HEADER = bytes.fromhex("3026B2758E66CF11A6D900AA0062CE6C")
_ASF_CONTENT = bytes.fromhex("3326B2758E66CF11A6D900AA0062CE6C")
_ASF_EXT = bytes.fromhex("40A4D0D207E3D21197F000A0C95EA850")


def _asf(b):
    if b[:16] != _ASF_HEADER:
        return None
    n = struct.unpack("<I", b[24:28])[0]
    p, out = 30, {}
    for _ in range(n):
        if p + 24 > len(b):
            break
        gid, size = b[p:p + 16], struct.unpack("<Q", b[p + 16:p + 24])[0]
        body = b[p + 24:p + size]
        if gid == _ASF_CONTENT and len(body) >= 10:
            ls = struct.unpack("<5H", body[:10])
            q = 10
            title = body[q:q + ls[0]].decode("utf-16-le", "replace").split("\0")[0]
            q += ls[0]
            author = body[q:q + ls[1]].decode("utf-16-le", "replace").split("\0")[0]
            out.update(title=title, artist=author)
        elif gid == _ASF_EXT and len(body) >= 2:
            q, cnt = 2, struct.unpack("<H", body[:2])[0]
            for _ in range(cnt):
                if q + 2 > len(body):  # (cut by a big picture: what came before it)
                    break
                nl = struct.unpack("<H", body[q:q + 2])[0]
                name = body[q + 2:q + 2 + nl].decode("utf-16-le", "replace").rstrip("\0")
                q += 2 + nl
                if q + 4 > len(body):
                    break
                vt, vl = struct.unpack("<HH", body[q:q + 4])
                val = body[q + 4:q + 4 + vl]
                q += 4 + vl
                if vt == 0:
                    v = val.decode("utf-16-le", "replace").rstrip("\0")
                    if name == "WM/AlbumTitle":
                        out["album"] = v
                    elif name == "WM/AlbumArtist" and not out.get("artist"):
                        out["artist"] = v
        p += max(size, 24)
    return out


def _vorbis(c):
    out = {}
    try:
        vl = struct.unpack("<I", c[:4])[0]
        q = 4 + vl
        n = struct.unpack("<I", c[q:q + 4])[0]
        q += 4
        for _ in range(n):
            ln = struct.unpack("<I", c[q:q + 4])[0]
            kv = c[q + 4:q + 4 + ln].decode("utf-8", "replace")
            q += 4 + ln
            k, _, v = kv.partition("=")
            k = k.upper()
            if k in ("TITLE", "ARTIST", "ALBUM") and v:
                out.setdefault(k.lower(), v)
    except struct.error:
        pass
    return out


def _flac(b):
    if b[:4] == b"fLaC":
        p = 4
        while p + 4 <= len(b):
            last, kind, ln = b[p] & 0x80, b[p] & 0x7F, int.from_bytes(b[p + 1:p + 4], "big")
            if kind == 4:
                return _vorbis(b[p + 4:p + 4 + ln])
            p += 4 + ln
            if last:
                break
        return {}
    if b[:4] == b"OggS":
        i = b.find(b"\x03vorbis")
        return _vorbis(b[i + 7:]) if i >= 0 else {}
    return None


def _mp4(b):
    if b[4:8] != b"ftyp":
        return None
    out = {}
    names = {b"\xa9nam": "title", b"\xa9ART": "artist", b"\xa9alb": "album"}
    for key, field in names.items():
        i = b.find(key)
        if i >= 0 and b[i + 8:i + 12] == b"data":
            ln = int.from_bytes(b[i + 4:i + 8], "big")
            out[field] = b[i + 20:i + 4 + ln].decode("utf-8", "replace")
    return out


def _riff(b):
    if b[:4] != b"RIFF":
        return None
    out = {}
    for key, field in ((b"INAM", "title"), (b"IART", "artist"), (b"IPRD", "album")):
        i = b.find(key)
        if i >= 0:
            ln = struct.unpack("<I", b[i + 4:i + 8])[0]
            out[field] = b[i + 8:i + 8 + ln].decode("latin-1").split("\0")[0]
    return out
