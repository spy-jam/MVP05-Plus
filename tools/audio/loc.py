"""The game's text files (data/feeng.loc and the other .loc files): read their strings, change some, write them back.

A .loc file: LOCH (header: the offset of LOCL), LOCI (string ids -> index; left as it is), LOCL (0, the string count,
each string's offset from the start of LOCL, then the strings: UTF-16LE, each ending in two 0 characters).
"""
import struct


def _chunks(data):
    p, out = 0, []
    while p + 8 <= len(data):
        tag, size = data[p:p + 4], struct.unpack("<I", data[p + 4:p + 8])[0]
        out.append((tag, p, size))
        if size < 8:
            break
        p += size
    return out


def _strings(data):
    """the LOCL chunk: (tag, where, size)"""
    found = next((c for c in _chunks(data) if c[0] == b"LOCL"), None)
    if found is None or found[1] + 16 > len(data):
        raise ValueError("it isn't one of the game's text files")
    return found


def read(data):
    """-> the strings, in order; ValueError when it isn't a whole text file (a mod's, say)"""
    tag, p, size = _strings(data)
    n = struct.unpack("<I", data[p + 12:p + 16])[0]
    if p + 16 + 4 * n > len(data):
        raise ValueError("it's cut short")
    offs = struct.unpack("<%dI" % n, data[p + 16:p + 16 + 4 * n])
    out = []
    for o in offs:
        q = e = p + o
        while data[e:e + 2] != b"\0\0":
            if e >= len(data):
                raise ValueError("it's cut short")
            e += 2
        out.append(data[q:e].decode("utf-16le"))
    return out


def write(data, changes, room=None):
    """the file with some strings changed ({index: new text}); everything else as it was. room: {index: characters}
    to leave for a string (0s after its text), for text that's rewritten in the game's memory later"""
    strings = read(data)
    for i, s in changes.items():
        strings[i] = s
    tag, p, size = _strings(data)
    n = len(strings)
    head = 16 + 4 * n
    offs, body = [], bytearray()
    for s in strings:
        offs.append(head + len(body))
        extra = max(0, (room or {}).get(len(offs) - 1, 0) - len(s))
        body += s.encode("utf-16le") + b"\0\0" * extra + b"\0\0\0\0"  # (each string ends in two 0 characters)
    locl = struct.pack("<II", 0, n) + struct.pack("<%dI" % n, *offs) + bytes(body)
    pad = b"\0" * (-(8 + len(locl)) % 4)
    chunk = b"LOCL" + struct.pack("<I", 8 + len(locl) + len(pad)) + locl + pad
    return data[:p] + chunk + data[p + size:]
