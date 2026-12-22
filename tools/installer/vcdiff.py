"""VCDIFF (RFC 3284) patch files, as xdelta3 reads and writes them: make one from an original and a patched file, and
apply one. Written for disc images that differ in a few places (a patched copy): equal stretches become copies from
the original, the rest is carried as data, so a 1.4 GB disc gives a patch of about the changed bytes.

  make(original, patched, out, app_header=b"", progress=None)   the patch file (no secondary compression)
  apply(original, patch, out, progress=None)                    the patched file; VCDIFFError when it can't
  app_header(patch)                                             what make() was given (xdelta3 keeps file names there)

apply() reads any VCDIFF without secondary compression or a custom code table: ours, and xdelta3's made with -S none
(xdelta3 -e -S none -s original patched out.xdelta). xdelta3 applies ours: xdelta3 -d -s original patch out.
"""
import struct
import zlib

MAGIC = b"\xd6\xc3\xc4\x00"
WINDOW = 1 << 22  # target bytes a window (4 MB: xdelta3 takes up to 16 MB)
VCD_SOURCE, VCD_TARGET, VCD_ADLER32 = 1, 2, 4
VCD_APPHEADER = 4


class VCDIFFError(Exception):
    pass


def _varint(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def _read_varint(b, p):
    n = 0
    while True:
        if p >= len(b):
            raise VCDIFFError("the patch file is cut short")
        c = b[p]
        p += 1
        n = (n << 7) | (c & 0x7F)
        if not c & 0x80:
            return n, p


def _adler32(b):
    return zlib.adler32(b) & 0xFFFFFFFF


# ---------------------------------------------------------------- the default code table (RFC 3284 5.6)

NOOP, ADD, RUN, COPY = 0, 1, 2, 3


def _default_table():
    t = [(RUN, 0, 0, NOOP, 0, 0)]  # 0: RUN size 0
    t += [(ADD, 0, 0, NOOP, 0, 0)] + [(ADD, s, 0, NOOP, 0, 0) for s in range(1, 18)]  # 1-18
    for mode in range(9):  # 19-162: COPY size 0 and 4-18, by mode
        t.append((COPY, 0, mode, NOOP, 0, 0))
        t += [(COPY, s, mode, NOOP, 0, 0) for s in range(4, 19)]
    for mode in range(6):  # 163-234: ADD 1-4 + COPY 4-6
        for a in range(1, 5):
            for c in range(4, 7):
                t.append((ADD, a, 0, COPY, c, mode))
    for mode in range(6, 9):  # 235-246: ADD 1-4 + COPY 4
        for a in range(1, 5):
            t.append((ADD, a, 0, COPY, 4, mode))
    for mode in range(9):  # 247-255: COPY 4 + ADD 1
        t.append((COPY, 4, mode, ADD, 1, 0))
    assert len(t) == 256
    return t


TABLE = _default_table()


# ---------------------------------------------------------------- making

def _diff(src, tgt):
    """[(kind, a, n)]: ("copy", offset, n) from src at the same offset, ("add", offset, n) from tgt, covering tgt"""
    out = []
    n, m = len(tgt), min(len(src), len(tgt))
    i, step = 0, 64
    while i < n:
        if i >= m:
            out.append(("add", i, n - i))
            break
        j = i
        while j < m and src[j:j + step] == tgt[j:j + step]:  # equal: whole chunks, then byte by byte
            j += step
        if j > m:
            j = m
        while j < m and src[j] == tgt[j]:
            j += 1
        if j > i:
            out.append(("copy", i, j - i))
            i = j
            continue
        while j < m and src[j:j + step] != tgt[j:j + step]:  # different: until a whole equal chunk
            j += step
        j = min(j, m)
        out.append(("add", i, j - i))
        i = j
    return out


def _window(src_seg, seg_pos, tgt):
    """one window's bytes: tgt from src_seg (the original's bytes at seg_pos; b"" for none)"""
    data, inst, addr = bytearray(), bytearray(), bytearray()
    for kind, a, n in _diff(src_seg, tgt):
        if kind == "copy":
            inst += b"\x13" + _varint(n)  # COPY size 0, mode 0 (VCD_SELF): the address as is
            addr += _varint(a)
        else:
            chunk = tgt[a:a + n]
            if n >= 8 and chunk.count(chunk[:1]) == n:
                inst += b"\x00" + _varint(n)  # RUN
                data += chunk[:1]
            else:
                inst += b"\x01" + _varint(n)  # ADD size 0
                data += chunk
    body = (_varint(len(tgt)) + b"\x00" + _varint(len(data)) + _varint(len(inst)) + _varint(len(addr)) +
            struct.pack(">I", _adler32(tgt)) + bytes(data) + bytes(inst) + bytes(addr))
    ind = (VCD_SOURCE if src_seg else 0) | VCD_ADLER32
    head = bytes([ind]) + (_varint(len(src_seg)) + _varint(seg_pos) if src_seg else b"")
    return head + _encoded(body)


def _encoded(body):
    # the delta encoding's length covers everything after it in the window (the checksum included)
    return _varint(len(body)) + body


def make(original, patched, out, app_header=b"", progress=None):
    """the VCDIFF patch turning the file original into patched, written to out"""
    import os
    total = os.path.getsize(patched)
    with open(original, "rb") as s, open(patched, "rb") as t, open(out, "wb") as o:
        o.write(MAGIC + bytes([VCD_APPHEADER if app_header else 0]))
        if app_header:
            o.write(_varint(len(app_header)) + app_header)
        pos = 0
        while True:
            tgt = t.read(WINDOW)
            if not tgt:
                break
            s.seek(pos)
            seg = s.read(len(tgt))
            o.write(_window(seg, pos, tgt))
            pos += len(tgt)
            if progress:
                progress(pos, total)


# ---------------------------------------------------------------- applying

class _Cache:
    def __init__(self):
        self.near = [0] * 4
        self.next = 0
        self.same = [0] * (3 * 256)

    def update(self, a):
        self.near[self.next] = a
        self.next = (self.next + 1) % 4
        self.same[a % (3 * 256)] = a

    def decode(self, addr, here, mode):
        b, p = addr
        if mode < 6:
            a, p = _read_varint(b, p)
            if mode == 1:
                a = here - a
            elif mode >= 2:
                a += self.near[mode - 2]
        else:
            a = self.same[(mode - 6) * 256 + b[p]]
            p += 1
        self.update(a)
        return a, (b, p)


def _header(b):
    if b[:4] != MAGIC:
        raise VCDIFFError("that isn't a VCDIFF (xdelta) patch file")
    ind = b[4]
    p = 5
    if ind & 1:
        raise VCDIFFError("this patch uses secondary compression: make it with xdelta3 -S none")
    if ind & 2:
        raise VCDIFFError("this patch uses its own code table, which isn't read here")
    app = b""
    if ind & VCD_APPHEADER:
        n, p = _read_varint(b, p)
        app, p = b[p:p + n], p + n
    return app, p


def app_header(patch):
    with open(patch, "rb") as f:
        return _header(f.read(1 << 16))[0]


def apply(original, patch, out, progress=None):
    """original patched by the VCDIFF file patch, written to out"""
    with open(patch, "rb") as f:
        b = f.read()
    _, p = _header(b)
    with open(original, "rb") as s, open(out, "wb") as o:
        while p < len(b):
            ind = b[p]
            p += 1
            seg = b""
            if ind & (VCD_SOURCE | VCD_TARGET):
                ln, p = _read_varint(b, p)
                pos, p = _read_varint(b, p)
                if ind & VCD_SOURCE:
                    s.seek(pos)
                    seg = s.read(ln)
                else:
                    o.flush()
                    with open(out, "rb") as back:
                        back.seek(pos)
                        seg = back.read(ln)
                if len(seg) != ln:
                    raise VCDIFFError("the patch is for a bigger file than this one: is it the right disc?")
            _, p = _read_varint(b, p)
            tlen, p = _read_varint(b, p)
            if b[p]:
                raise VCDIFFError("this patch's windows are compressed (make it with xdelta3 -S none)")
            p += 1
            dlen, p = _read_varint(b, p)
            ilen, p = _read_varint(b, p)
            alen, p = _read_varint(b, p)
            want = None
            if ind & VCD_ADLER32:
                want = struct.unpack_from(">I", b, p)[0]
                p += 4
            data, inst, addr = b[p:p + dlen], b[p + dlen:p + dlen + ilen], b[p + dlen + ilen:p + dlen + ilen + alen]
            p += dlen + ilen + alen
            tgt = bytearray()
            cache = _Cache()
            dp, ip, ap = 0, 0, (addr, 0)
            while ip < len(inst):
                code = inst[ip]
                ip += 1
                for kind, size, mode in (TABLE[code][0:3], TABLE[code][3:6]):
                    if kind == NOOP:
                        continue
                    if size == 0:
                        size, ip = _read_varint(inst, ip)
                    if kind == ADD:
                        tgt += data[dp:dp + size]
                        dp += size
                    elif kind == RUN:
                        tgt += data[dp:dp + 1] * size
                        dp += 1
                    else:
                        here = len(seg) + len(tgt)
                        a, ap = cache.decode(ap, here, mode)
                        if a + size <= len(seg):
                            tgt += seg[a:a + size]
                        else:  # (reaching into the window's own output, byte by byte)
                            for k in range(size):
                                x = a + k
                                tgt.append(seg[x] if x < len(seg) else tgt[x - len(seg)])
            if len(tgt) != tlen:
                raise VCDIFFError("the patch file is damaged (a window's length is wrong)")
            if want is not None and _adler32(bytes(tgt)) != want:
                raise VCDIFFError("the result doesn't match the patch's checksum: is it the right disc, unchanged?")
            o.write(tgt)
            if progress:
                progress(p, len(b))
