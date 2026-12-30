"""Play in MVP 06 (play06.py): which MVP06-Plus, what it lacks, on and off."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import play06 as P  # noqa: E402

with tempfile.TemporaryDirectory() as d:
    here, there = os.path.join(d, "05"), os.path.join(d, "MVP 06 é")
    os.makedirs(here)
    os.makedirs(there)
    assert P.folder(here) == "" and P.problem("") and "MVP06.exe" in P.problem(there)

    def put(*parts):
        os.makedirs(os.path.dirname(os.path.join(there, *parts)), exist_ok=True)
        open(os.path.join(there, *parts), "wb").close()
    for part, says in ((("MVP06.exe",), P.LAUNCHER), ((P.LAUNCHER,), "installed"), (("assets", "default.xbe"), "MLB teams")):
        put(*part)
        assert says in P.problem(there), (part, P.problem(there))
    put(*P.MOD)
    assert P.problem(there) is None
    P.set_folder(here, there)
    assert P.folder(here) == there
    P.set_folder(here, "")
    assert P.folder(here) == ""
print("ok")
