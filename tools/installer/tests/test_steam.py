"""Add to Steam never loses another game: made-up Steam folders. python3 tests/test_steam.py [another steam.py]"""
import builtins
import importlib.util
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
spec = importlib.util.spec_from_file_location("steam_", sys.argv[1] if len(sys.argv) > 1 else
                                              os.path.join(HERE, "..", "steam.py"))
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
fails = []


def check(what, ok):
    print("ok  " if ok else "FAIL", what)
    if not ok:
        fails.append(what)


def s(k, v):
    return b"\x01" + k.encode() + b"\0" + (v if isinstance(v, bytes) else v.encode()) + b"\0"


def vdf(*games):
    return b"\x00shortcuts\0" + b"".join(b"\x00" + str(i).encode() + b"\0" + g + b"\x08" for i, g in enumerate(games)) + b"\x08\x08"


def game(name, exe, a="AppName", e="Exe", appid=77):
    return (b"\x02appid\0" + struct.pack("<i", appid) if appid else b"") + s(a, name) + s(e, exe)


def run(lists, *acts, locked=None):
    """the lists (None: no file) as accounts, then acts -> (each list after, what each act gave, the grid files left)"""
    with tempfile.TemporaryDirectory() as d:
        root = os.path.join(d, "game")
        os.makedirs(root)
        open(os.path.join(root, "MVP05.exe"), "wb").close()
        accs = [os.path.join(d, "steam", "userdata", str(i + 1)) for i in range(len(lists))]
        paths = [os.path.join(a, "config", "shortcuts.vdf") for a in accs]
        for p, data in zip(paths, lists):
            os.makedirs(os.path.join(os.path.dirname(p), "grid"))
            open(os.path.join(os.path.dirname(p), "grid", "0123.png"), "wb").close()
            if data is not None:
                with open(p, "wb") as f:
                    f.write(data)
        S.steam_dirs, S.accounts, S.on_linux = lambda: [os.path.join(d, "steam")], lambda st: accs, lambda: False
        real = builtins.open

        def guarded(f, mode="r", *a, **k):
            if locked is not None and f == paths[locked] and "r" in mode:
                raise PermissionError(13, "locked", f)
            return real(f, mode, *a, **k)
        S.open = guarded
        got = []
        for act in acts:
            try:
                got.append(getattr(S, act)(root))
            except Exception as ex:
                got.append(ex)
        after = []
        for p in paths:
            after.append(real(p, "rb").read() if os.path.isfile(p) else None)
        kept = [real(p + ".before-mvp05", "rb").read() if os.path.isfile(p + ".before-mvp05") else None for p in paths]
        return after, got, os.listdir(os.path.join(os.path.dirname(paths[0]), "grid")), kept


two = vdf(game("Dolphin", '"C:\\d.exe"'), game("RPCS3", '"C:\\r.exe"', appid=78))
a, g, _, k = run([two], "add", "status", "add", "status", "remove", "status")
check("add, add again, remove: the list ends as it began", a == [two] and g[1] == (1, 1) and g[3] == (1, 1) and g[5] == (0, 1))
a, g, _, k = run([two], "add")
check("the list it replaces is kept beside it", k == [two] and b"Dolphin" in a[0] and b"RPCS3" in a[0])
a, g, _, _ = run([None], "add", "status")
check("no shortcuts.vdf yet: one is made", g == [1, (1, 1)])
a, g, _, _ = run([two], "add", locked=0)
check("a list that can't be read isn't replaced", a == [two] and isinstance(g[0], OSError))
a, g, _, _ = run([two + b"\x08"], "add", "remove")
check("a list an earlier MVP05-Plus wrote (one 0x08 too many) can be changed, and is put right", a == [two] and g == [1, 1])
check("the file ends as Steam ends it", S.vdf_dump({"shortcuts": {}}) == b"\x00shortcuts\x00\x08\x08")
low = vdf(game("Dolphin", '"C:\\d.exe"', "appname", "exe", 0), game("RPCS3", '"C:\\r.exe"', "appname", "exe", 0))
a, g, grid, _ = run([low], "status", "remove")
check("appname/exe: not taken for ours, nothing removed", a == [low] and g == [(0, 1), 0] and "0123.png" in grid)
a, g, _, _ = run([low], "add", "remove")
check("appname/exe: add and remove leave them alone", a == [low])
blank = vdf(game("Notes", ""), game("Dolphin", '"C:\\d.exe"'))
a, g, _, _ = run([blank], "add", "remove")
check("a blank Exe is kept", a == [blank])
odd = vdf(game(b"Pok\xe9mon", '"C:\\p.exe"'))
a, g, _, _ = run([odd], "add", "remove")
check("a name that isn't UTF-8 is kept", a == [odd])
cut = two[:-9]
a, g, _, _ = run([cut], "add", "remove")
check("a list cut short is left alone", a == [cut] and all(isinstance(z, OSError) for z in g))
a, g, _, _ = run([two, cut], "add")
check("two accounts, one unreadable: neither is changed", a == [two, cut] and isinstance(g[0], OSError))
ours = vdf(game("Dolphin", '"C:\\d.exe"'), game(S.NAME, '"C:\\MVP05.exe"', appid=0))
a, g, grid, _ = run([ours, cut], "remove")
check("remove goes on past an account it can't read", a == [vdf(game("Dolphin", '"C:\\d.exe"')), cut] and g == [1])
check("ours with no appid: no one else's artwork goes", "0123.png" in grid)
with tempfile.TemporaryDirectory() as d:
    S.open = builtins.open
    os.makedirs(os.path.join(d, "config"))
    c = os.path.join(d, "config", "config.vdf")
    text = b'"InstallConfigStore"\n{\n\t"Steam"\n\t{\n\t\t"n"\t"caf\xe9"\n\t}\n}\n'
    with open(c, "wb") as f:
        f.write(text)
    try:
        ok = S._set_compat(d, 123)
    except ValueError:
        ok = False
    with open(c, "rb") as f:
        new = f.read()
    check("config.vdf: added to, the rest as it was, a copy kept", ok and b'"123"' in new and b"\r" not in new and
          b"caf\xe9" in new and os.path.isfile(c + ".before-mvp05"))
print("all good" if not fails else f"{len(fails)} failed")
sys.exit(bool(fails))
