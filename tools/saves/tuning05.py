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


# the Gameplay Adjustments' settings and the game's values
GAMEPLAY_DEFAULTS = {"contact_effect": 100, "power_effect": 100, "zone_effect": 100, "blown_calls": 3, "arguments": 10,
                     "tired_injuries": 20, "pitch_pace": 100}
PITCH_WAITS = {  # the CPU pitchers' seconds before a pitch: against the CPU (CC), against you (CU)
    "CCSameBatter_NoRunners": 0.5, "CCNewBatter_NoRunners": 0.75, "CCSameBatter_WithRunners": 1.0,
    "CCNewBatter_WithRunners": 1.0, "CCRunnerIncreasesLead": 2.0, "CUSameBatter_NoRunners": 1.0,
    "CUNewBatter_NoRunners": 1.5, "CUSameBatter_WithRunners": 1.5, "CUNewBatter_WithRunners": 2.0,
    "CURunnerIncreasesLead": 2.0}


def gameplay_edits(settings):
    """[(record, field, value)] for the Gameplay Adjustments that differ from the game's: the same as the game makes
    (src/common/gameplay_tuning.h)"""
    v = {}
    for k, d in GAMEPLAY_DEFAULTS.items():
        try:
            v[k] = max(0, int(settings.get(k, d)))
        except (TypeError, ValueError):
            v[k] = d
    out, num = [], lambda x: f"{x:.3f}"
    for key, most, field in (("contact_effect", 0.15, "ContQuality%sMod_ContactAttr4Pitch"),
                             ("power_effect", 0.15, "BallSpeed%sMod_BatterPower"),
                             ("zone_effect", 0.10, "ContQuality%sMod_HotColdZone")):
        if v[key] != 100:
            by = most * min(v[key], 300) / 100
            out += [("batterai", field % "Min", num(1 - by)), ("batterai", field % "Max", num(1 + by))]
    if v["blown_calls"] != 3:
        out += [("blowncall", f"{b}Probability", num(min(v["blown_calls"], 100) / 100))
                for b in ("FirstBase", "SecondBase", "ThirdBase", "Home")]
    if v["arguments"] != 10:
        out.append(("arguments", "ProbabilityOnCloseCalls", num(min(v["arguments"], 100) / 100)))
    if v["tired_injuries"] != 20:
        out.append(("pitcher", "LowEnergyInjury", num(min(v["tired_injuries"], 100) / 100)))
    if v["pitch_pace"] != 100:
        out += [("pitcher", f, num(min(5.0, s * v["pitch_pace"] / 100))) for f, s in PITCH_WAITS.items()]
    return out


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
