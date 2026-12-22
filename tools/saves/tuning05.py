"""The game's gameplay tuning, from your datafile.big (data/datafile/datafile.big): datafile.txt's named records.

A field-names line is "0xID count records;index name;..." and the records after it that use those names are
"0xID count<name>;index value;...". FORMAT_NOTES "Gameplay tuning" says what the records do.

  records(root)                 {record name: {field: value}}
  python tuning05.py <game folder> [record ...]   print them (with no names: every gameplay record)
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATAFILE = ("data", "datafile", "datafile.big")

# the records that tune play itself (the rest are cameras, lights, effects, animations and the front end)
GAMEPLAY = ("batter", "batterai", "cpubatter", "batterpitcher", "pitcher", "pitchtypes", "fastball", "twoseam",
            "cutter", "sinker", "slider", "slurve", "curve", "knucklecurve", "changeup", "circlechange", "palmball",
            "forkball", "splitfinger", "screwball", "knuckle", "runner", "stealtune", "hitnrun", "skillbase",
            "rookie", "pro", "allstar", "mvp", "ball", "baseball", "globals", "emotion", "MomentImpactVariables",
            "blowncall", "arguments", "tier1", "tier2", "tier3", "tier4", "tier5", "tier6", "fintweak")


def parse(text):
    out, names = {}, {}
    for line in text.splitlines():
        m = re.match(r"(0x[0-9a-fA-F]+) (\d+)(?: (\d+);|<([^>]*)>;)(.*)", line)
        if not m:
            continue
        _id, _n, _count, name, rest = m.groups()
        items = [p for p in rest.split(";") if p]
        if name is None:
            names = dict(p.partition(" ")[::2] for p in items)
            continue
        out[name] = {names.get(i, i): v for i, v in (p.partition(" ")[::2] for p in items)}
    return out


def records(root):
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "installer"))
    import potd
    with open(os.path.join(root, *DATAFILE), "rb") as f:
        d = potd._big_dir(f)
        off, size = d["datafile.txt"]
        f.seek(off)
        data = f.read(size)
    try:
        data = potd._unpack(data)
    except Exception:
        pass
    return parse(data.decode("latin-1"))


if __name__ == "__main__":
    recs = records(sys.argv[1])
    for name in sys.argv[2:] or GAMEPLAY:
        r = recs.get(name)
        if r is None:
            continue
        print(f"[{name}]")
        for k in sorted(r, key=str.lower):
            if r[k] != "":
                print(f"  {k} = {r[k]}")
