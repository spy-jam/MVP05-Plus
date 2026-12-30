"""PS2 memory card images (PCSX2's .ps2, or a card dumped from a console): the saves on them read out, and a save's
file replaced by one of the same size in a copy of the card (replace_file).

The card is 512-byte pages, each followed by 16 bytes of error-correcting code in a full image (8 MB cards:
8,650,752 bytes), in clusters of two pages. A superblock at the start gives the allocation start, the root
directory's cluster and the clusters holding the FAT (by an indirect list); a file's clusters are chained through
the FAT. Directory entries are 512 bytes: mode, length, first cluster, name. A page's 16 code bytes are 3 per 128
bytes of the page (a column parity and two line parities, the Hamming code of mymc's ps2mc_ecc) and 4 zeros.
"""
import struct

MAGIC = b"Sony PS2 Memory Card Format "
DF_EXISTS, DF_DIR, DF_FILE = 0x8000, 0x0020, 0x0010


class CardError(Exception):
    pass


def _parity(b):
    b ^= b >> 4
    b ^= b >> 2
    b ^= b >> 1
    return b & 1


_PARITY = [_parity(b) for b in range(256)]
_COLUMN = [sum(_PARITY[b & m] << i for i, m in enumerate((0x55, 0x33, 0x0F, 0x00, 0xAA, 0xCC, 0xF0)))
           for b in range(256)]


def page_ecc(page):
    """The 16 error-correcting bytes of a 512-byte page."""
    out = bytearray()
    for k in range(0, 512, 128):
        col, line0, line1 = 0x77, 0x7F, 0x7F
        for i, b in enumerate(page[k:k + 128]):
            col ^= _COLUMN[b]
            if _PARITY[b]:
                line0 ^= ~i
                line1 ^= i
        out += bytes((col & 0xFF, line0 & 0x7F, line1 & 0xFF))
    return bytes(out) + bytes(4)


class Card:
    def __init__(self, data):
        if data[:28] != MAGIC:
            raise CardError("not a PS2 memory card image")
        (self.page_len, self.ppc, _, _, self.clusters, self.alloc_off, self.alloc_end,
         self.rootdir) = struct.unpack_from("<HHHHIIII", data, 40)
        if self.page_len != 512 or self.ppc != 2:
            raise CardError("a PS2 memory card this doesn't read (page or cluster size)")
        self.ifc = [c for c in struct.unpack_from("<32I", data, 0x50) if c]
        self.data = data
        pages = self.clusters * self.ppc
        if len(data) == pages * 528:
            self.stride = 528  # with the error-correcting bytes
        elif len(data) == pages * 512:
            self.stride = 512
        else:
            raise CardError("the card image isn't a whole card")
        self.cluster_len = self.page_len * self.ppc
        self._fat = None

    def page(self, n):
        o = n * self.stride
        return self.data[o:o + self.page_len]

    def cluster(self, c):
        return b"".join(self.page(c * self.ppc + i) for i in range(self.ppc))

    def fat(self):
        """The FAT as one list of entries (cluster numbers relative to the allocation start)."""
        if self._fat is None:
            per = self.cluster_len // 4
            out = []
            for ic in self.ifc:
                for fc in struct.unpack(f"<{per}I", self.cluster(ic)):
                    if fc == 0xFFFFFFFF:
                        break
                    out.extend(struct.unpack(f"<{per}I", self.cluster(fc)))
            self._fat = out
        return self._fat

    def chain(self, first):
        fat, out, c = self.fat(), [], first
        while len(out) <= self.clusters:
            out.append(c)
            if c >= len(fat):
                raise CardError("the card's file table is damaged")
            nxt = fat[c]
            if not nxt & 0x80000000:
                raise CardError("the card's file table is damaged")
            nxt &= 0x7FFFFFFF
            if nxt == 0x7FFFFFFF:
                return out
            c = nxt
        raise CardError("the card's file table loops")

    def read(self, first, length):
        out = b"".join(self.cluster(self.alloc_off + c) for c in self.chain(first))
        if len(out) < length:
            raise CardError("a file on the card is cut short")
        return out[:length]

    def entries(self, first, count):
        """[{name, mode, length, cluster}] of a directory (its . and .. left out)."""
        raw = self.read(first, count * 512)
        out = []
        for i in range(count):
            e = raw[i * 512:(i + 1) * 512]
            mode, length = struct.unpack_from("<HxxI", e, 0)
            cluster = struct.unpack_from("<I", e, 0x10)[0]
            name = e[0x40:0x60].split(b"\0")[0].decode("latin-1")
            if mode & DF_EXISTS and name not in (".", ".."):
                out.append({"name": name, "mode": mode, "length": length, "cluster": cluster})
        return out

    def root(self):
        first = self.page(self.alloc_off * self.ppc + self.rootdir * self.ppc)
        count = struct.unpack_from("<I", first, 4)[0]  # the root's "." entry holds the directory's length
        return self.entries(self.rootdir, count)

    def find(self, folder, name):
        """The directory entry of a file in a save folder."""
        for d in self.root():
            if d["mode"] & DF_DIR and d["name"] == folder:
                for f in self.entries(d["cluster"], d["length"]):
                    if f["mode"] & DF_FILE and f["name"] == name:
                        return f
        raise CardError(f"{folder}/{name} isn't on the card")

    def replace_file(self, folder, name, data):
        """A copy of the card image with that file's bytes replaced by data (the same length: its clusters and
        directory entry stay as they are), each page written given its error-correcting bytes again."""
        f = self.find(folder, name)
        if len(data) != f["length"]:
            raise CardError(f"{name} on the card is {f['length']} bytes, not {len(data)}")
        out = bytearray(self.data)
        padded = bytes(data) + b"\0" * (-len(data) % self.cluster_len)
        for k, c in enumerate(self.chain(f["cluster"])):
            if k * self.cluster_len >= len(data):
                break
            for i in range(self.ppc):
                page = padded[k * self.cluster_len + i * self.page_len:k * self.cluster_len + (i + 1) * self.page_len]
                last = (k * self.cluster_len + (i + 1) * self.page_len) > len(data)
                o = ((self.alloc_off + c) * self.ppc + i) * self.stride
                if last:  # the end of the file: what's past it on the page stays as the card had it
                    keep = len(data) - (k * self.cluster_len + i * self.page_len)
                    if keep <= 0:
                        continue
                    page = page[:keep] + bytes(out[o + keep:o + self.page_len])
                out[o:o + self.page_len] = page
                if self.stride == 528:
                    out[o + 512:o + 528] = page_ecc(page)
        new = Card(bytes(out))
        if new.read(f["cluster"], f["length"]) != bytes(data):
            raise CardError("the save didn't read back from the card")
        return bytes(out)

    def saves(self):
        """{save folder name: {file name: bytes}} for every save on the card."""
        out = {}
        for d in self.root():
            if not d["mode"] & DF_DIR:
                continue
            files = {}
            for f in self.entries(d["cluster"], d["length"]):
                if f["mode"] & DF_FILE:
                    files[f["name"]] = self.read(f["cluster"], f["length"]) if f["length"] else b""
            out[d["name"]] = files
        return out


def to_psu(folder, files):
    """A save as a .psu (EMS/uLaunchELF's format): a header for the folder, its . and .., then each file."""
    def entry(mode, length, name):
        e = bytearray(512)
        struct.pack_into("<HxxI", e, 0, mode, length)
        e[0x40:0x40 + len(name)] = name.encode("latin-1")[:32]
        return bytes(e)
    out = bytearray(entry(0x8427, len(files) + 2, folder) + entry(0x8427, 0, ".") + entry(0x8427, 0, ".."))
    for name, data in files.items():
        out += entry(0x8497, len(data), name) + data + b"\0" * ((-len(data)) % 1024)
    return bytes(out)


# ---- Action Replay MAX saves (.max) ----
# a head (what it is, a checksum, the save's folder and title, sizes), then its files in a row (size, name, data),
# squeezed with Haruhiko Okumura's LZARI. With AI_Farmer's reader (his roster converter for Excel) as the guide
MAX_MAGIC = b"Ps2PowerSave"
_N, _F, _THRESHOLD, _CHARS = 4096, 60, 2, 256 - 2 + 60
_Q1, _Q2, _Q3, _Q4 = 1 << 15, 2 << 15, 3 << 15, 4 << 15


def is_max(data):
    return data[:12] == MAX_MAGIC


def _lzari(src, size):
    """size bytes out of an LZARI stream"""
    bits, count = int.from_bytes(src, "big"), len(src) * 8
    text = bin(bits)[2:].zfill(count) if count else ""   # (a bit at a time from a string: the quickest in plain Python)
    pos, low, high = 17, 0, _Q4
    value = int(text[:17].ljust(17, "0"), 2)
    sym_of = [0] * _CHARS                                # a character's place in the table, most used first
    char_of, freq, cum = [0] * (_CHARS + 1), [0] * (_CHARS + 1), [0] * (_CHARS + 1)
    for s in range(_CHARS, 0, -1):
        sym_of[s - 1], char_of[s], freq[s] = s, s - 1, 1
        cum[s - 1] = cum[s] + 1
    place = [0] * (_N + 1)
    for i in range(_N, 0, -1):
        place[i - 1] = place[i] + 10000 // (i + 200)
    ring, r, out = bytearray(b" " * (_N - _F) + bytes(_F)), _N - _F, bytearray()

    def pick(table, last):
        """the entry the stream's value falls in, and the stream moved past it"""
        nonlocal low, high, value, pos
        span, total = high - low, table[0]
        x = ((value - low + 1) * total - 1) // span
        i, j = 1, last
        while i < j:
            m = (i + j) // 2
            if table[m] > x:
                i = m + 1
            else:
                j = m
        high, low = low + span * table[i - 1] // total, low + span * table[i] // total
        while True:
            if low >= _Q2:
                value -= _Q2
                low -= _Q2
                high -= _Q2
            elif low >= _Q1 and high <= _Q3:
                value -= _Q1
                low -= _Q1
                high -= _Q1
            elif high > _Q2:
                return i
            low += low
            high += high
            value += value + (pos < count and text[pos] == "1")
            pos += 1

    while len(out) < size:
        if pos > count + 64:
            raise CardError("the .max save is cut short")
        s = pick(cum, _CHARS)
        c = char_of[s]
        if cum[0] >= 0x7FFF:
            total = 0
            for i in range(_CHARS, 0, -1):
                cum[i] = total
                freq[i] = (freq[i] + 1) >> 1
                total += freq[i]
            cum[0] = total
        i = s
        while freq[i] == freq[i - 1]:
            i -= 1
        if i < s:
            a, b = char_of[i], char_of[s]
            char_of[i], char_of[s], sym_of[a], sym_of[b] = b, a, s, i
        freq[i] += 1
        cum[:i] = [v + 1 for v in cum[:i]]
        if c < 256:
            out.append(c)
            ring[r] = c
            r = (r + 1) & (_N - 1)
        else:
            at = (r - (pick(place, _N) - 1) - 1) & (_N - 1)
            for k in range(c - 255 + _THRESHOLD):
                b = ring[(at + k) & (_N - 1)]
                out.append(b)
                ring[r] = b
                r = (r + 1) & (_N - 1)
    return bytes(out[:size])


def read_max(data):
    """(the save's folder name, {file name: bytes}) of an Action Replay MAX save"""
    if not is_max(data) or len(data) <= 0x5C:
        raise CardError("that isn't an Action Replay MAX save (.max)")
    count, size = struct.unpack_from("<II", data, 0x54)
    if not 1 <= count <= 100 or not 36 <= size <= 16 << 20:
        raise CardError("that .max save is damaged")
    folder = data[0x10:0x30].split(b"\0")[0].decode("latin-1")
    all_, p, files = _lzari(data[0x5C:], size), 0, {}
    for _ in range(count):
        if p + 36 > size:
            raise CardError("that .max save is damaged")
        n = struct.unpack_from("<I", all_, p)[0]
        name = all_[p + 4:p + 36].split(b"\0")[0].decode("latin-1")
        if not name or n > size - p - 36:
            raise CardError("that .max save is damaged")
        files[name] = all_[p + 36:p + 36 + n]
        p = (p + 36 + n + 8 + 15) // 16 * 16 - 8
    return folder, files


def max_to_psu(data):
    return to_psu(*read_max(data))
