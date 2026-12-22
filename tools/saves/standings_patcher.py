#!/usr/bin/env python3
"""
MVP Baseball 2005 - RAM Patcher v13, Xbox recomp (MVP05.exe) port
================================================================
Finds the majors' standings in MVP05.exe (at a fixed distance from the loaded player database), shows them
projected to 162 games and writes that. You enter your season length at startup: clubs that haven't played half of
it aren't projected.

Run while MVP05.exe has the dynasty loaded on the season screen.
Then save the dynasty from within the game normally.

"""

import sys, ctypes, ctypes.wintypes

TARGET_GAMES = 162

TEAMS = [
    "ANA","OAK","SEA","TEX","CWS","CLE","DET","KC ",
    "MIN","BAL","BOS","NYY","TB ","TOR","ARI","COL",
    "LAD","SD ","SF ","CHC","CIN","HOU","MIL","PIT",
    "STL","ATL","FLA","WAS","NYM","PHI"
]

PROCESS_NAME = "mvp05.exe"
GUEST_LO, GUEST_HI = 0x100000000, 0x200000000   # where the recomp maps the emulated Xbox RAM


# ── Recomp access ─────────────────────────────────────────────────────────────

def find_dolphin_pid():   # name kept from the Dolphin version; finds MVP05.exe
    k = ctypes.windll.kernel32
    class PE32(ctypes.Structure):
        _fields_ = [
            ("dwSize",              ctypes.wintypes.DWORD),
            ("cntUsage",            ctypes.wintypes.DWORD),
            ("th32ProcessID",       ctypes.wintypes.DWORD),
            ("th32DefaultHeapID",   ctypes.c_size_t),
            ("th32ModuleID",        ctypes.wintypes.DWORD),
            ("cntThreads",          ctypes.wintypes.DWORD),
            ("th32ParentProcessID", ctypes.wintypes.DWORD),
            ("pcPriClassBase",      ctypes.c_long),
            ("dwFlags",             ctypes.wintypes.DWORD),
            ("szExeFile",           ctypes.c_char * 260),
        ]
    snap = k.CreateToolhelp32Snapshot(2, 0)
    e = PE32(); e.dwSize = ctypes.sizeof(PE32)
    pid = None
    if k.Process32First(snap, ctypes.byref(e)):
        while True:
            if e.szExeFile.lower() == PROCESS_NAME.encode():
                pid = e.th32ProcessID; break
            if not k.Process32Next(snap, ctypes.byref(e)): break
    k.CloseHandle(snap)
    return pid


def find_gc_ram(h):
    regions = find_all_gc_ram(h)
    return regions[0] if regions else (None, None)

def find_all_gc_ram(h):
    k = ctypes.windll.kernel32
    class MBI(ctypes.Structure):
        _fields_ = [
            ("BaseAddress",       ctypes.c_void_p),
            ("AllocationBase",    ctypes.c_void_p),
            ("AllocationProtect", ctypes.wintypes.DWORD),
            ("PartitionId",       ctypes.wintypes.WORD),
            ("RegionSize",        ctypes.c_size_t),
            ("State",             ctypes.wintypes.DWORD),
            ("Protect",           ctypes.wintypes.DWORD),
            ("Type",              ctypes.wintypes.DWORD),
        ]
    k.VirtualQueryEx.argtypes = [ctypes.wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
    addr = 0; mbi = MBI(); guest = []; other = []
    while addr < 0x7FFFFFFFFFFF:
        if not k.VirtualQueryEx(h, ctypes.c_void_p(addr),
                                ctypes.byref(mbi), ctypes.sizeof(mbi)): break
        base = mbi.BaseAddress or 0
        # committed, writable (RW / RWX / WC), not guard/no-access, 1 MB or more
        if (mbi.State == 0x1000 and (mbi.Protect & 0xCC) and not (mbi.Protect & 0x101)
                and mbi.RegionSize >= 0x100000):
            (guest if GUEST_LO <= base < GUEST_HI else other).append((base, mbi.RegionSize))
        addr = base + (mbi.RegionSize or 0x1000)
    return guest or other     # the emulated Xbox RAM; everything else only if it was not found


def _rpm_types(k):
    k.ReadProcessMemory.argtypes  = [ctypes.wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    k.WriteProcessMemory.argtypes = [ctypes.wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    k.OpenProcess.restype = ctypes.wintypes.HANDLE
    k.CreateToolhelp32Snapshot.restype = ctypes.wintypes.HANDLE

def read_full_ram(h, host_base, ram_size):
    k   = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(ram_size)
    n   = ctypes.c_size_t(0)
    k.ReadProcessMemory(h, ctypes.c_void_p(host_base), buf, ram_size, ctypes.byref(n))
    return bytearray(buf.raw[:n.value])


def read_small(h, host_addr, size):
    k   = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(size)
    n   = ctypes.c_size_t(0)
    k.ReadProcessMemory(h, ctypes.c_void_p(host_addr), buf, size, ctypes.byref(n))
    return bytearray(buf.raw[:n.value])


def write_bytes(h, host_addr, data):
    k   = ctypes.windll.kernel32
    buf = (ctypes.c_char * len(data))(*data)
    n   = ctypes.c_size_t(0)
    ok  = k.WriteProcessMemory(h, ctypes.c_void_p(host_addr), buf, len(data), ctypes.byref(n))
    return ok and n.value == len(data)


# ── Standings detection ───────────────────────────────────────────────────────

NAME = b"attrib.dat\x00\xbb"  # the loaded player database, as the Team Changer finds it
STANDINGS = -0xCAA4            # from its name to the majors' standings: 30 clubs x [W1][L1][W2][L2]
                               # (in every memory capture of both builds tried; the minors' tables follow)


def checked_block(data, offset, season_games):
    """(True, fmt, records) if the 120 bytes are the majors' standings of a season this long, else (0, None, None).
    fmt: 'A' before the All-Star break (W L 0 0), 'B' after it (W L for each half). Every win is another club's
    loss, so the two totals are always equal; each club has played at least half the season."""
    d = data[offset:offset + 120]
    if len(d) < 120:
        return 0, None, None
    recs = [(d[o] + d[o + 2], d[o + 1] + d[o + 3]) for o in range(0, 120, 4)]
    if sum(w for w, _ in recs) != sum(l for _, l in recs):
        return 0, None, None
    if any(not max(1, season_games * 0.5) <= w + l <= 163 for w, l in recs):
        return 0, None, None
    return True, 'B' if any(d[2::4]) or any(d[3::4]) else 'A', recs


def scan_ram(ram, season_games):
    """(offset, fmt, records) of the majors' standings in the game's memory, or (None, None, None)"""
    i = ram.find(NAME)
    while i >= 0:
        if i + STANDINGS >= 0:
            ok, fmt, recs = checked_block(ram, i + STANDINGS, season_games)
            if ok:
                return i + STANDINGS, fmt, recs
        i = ram.find(NAME, i + 1)
    return None, None, None


# ── Projection ────────────────────────────────────────────────────────────────

def project(w, l):
    gp = w+l
    if gp == 0: return 81, 81
    pw = max(0, min(TARGET_GAMES, round(w/gp*TARGET_GAMES)))
    return pw, TARGET_GAMES-pw


def build_patch(fmt, data, offset, records):
    out = bytearray(120)
    for i,(w,l) in enumerate(records):
        pw,pl = project(w,l)
        if fmt == 'B':
            pw1=pw//2; pw2=pw-pw1; pl1=pl//2; pl2=pl-pl1
            out[i*4]=pw1; out[i*4+1]=pl1; out[i*4+2]=pw2; out[i*4+3]=pl2
        else:
            out[i*4]=pw; out[i*4+1]=pl; out[i*4+2]=0; out[i*4+3]=0
    return out


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    if sys.platform != 'win32':
        print("Requires Windows."); sys.exit(1)

    print("=" * 55)
    print("  MVP Baseball 2005 - RAM Patcher v13 (Xbox recomp)")
    print("=" * 55)
    print()
    print("STEP 1: Simulate to end of season")
    print("STEP 2: SAVE THE DYNASTY to memory card")
    print("STEP 3: Run this patcher immediately after saving")
    print()
    print()

    # Ask for season length
    while True:
        try:
            val = input("How many games is your season schedule? (e.g. 30, 60, 82, 162): ").strip()
            season_games = int(val)
            if 1 <= season_games <= 162:
                break
            print("Please enter a number between 1 and 162.")
        except ValueError:
            print("Please enter a number.")

    print()

    # Connect
    _rpm_types(ctypes.windll.kernel32)
    print("Connecting to MVP05.exe...", end=" ", flush=True)
    pid = find_dolphin_pid()
    if not pid:
        print("\nERROR: MVP05.exe not found. Start the game first.")
        input("\nPress Enter to exit..."); sys.exit(1)

    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x0030|0x0400, False, pid)
    if not h:
        print("\nERROR: Can't open MVP05.exe (try as Administrator)")
        input("\nPress Enter to exit..."); sys.exit(1)

    all_regions = find_all_gc_ram(h)
    if not all_regions:
        print("\nERROR: game memory not found. Is the game loaded?")
        k.CloseHandle(h); input("\nPress Enter to exit..."); sys.exit(1)

    host_base = all_regions[0][0]
    print(f"Connected. ({len(all_regions)} regions)\n")

    gc_offset   = None
    fmt         = None
    records     = None
    active_base = host_base

    if gc_offset is None:
        print(f"Scanning RAM for {season_games}-game season standings...")
        for ridx, (rb, rs) in enumerate(all_regions):
            print(f"  Region {ridx+1}/{len(all_regions)} ", end="", flush=True)
            print("Progress: ", end="", flush=True)
            ram = read_full_ram(h, rb, rs)
            off, f, recs = scan_ram(ram, season_games)
            if off is not None:
                sc, _, _ = checked_block(ram, off, season_games)
                if sc > 0:
                    gc_offset = off; fmt = f; records = recs; active_base = rb
                    print(f"  Found! {hex(rb+off)}")
                    print()
                    break
            else:
                print("  no match")

        if gc_offset is None:
            print("\nERROR: Could not find standings.")
            print("Make sure you are on the dynasty SEASON screen.")
            k.CloseHandle(h); input("\nPress Enter to exit..."); sys.exit(1)

    host_base = active_base

    # Show standings
    fmt_name = {'A':'[W][L][00][00]', 'B':'[W1][L1][W2][L2] split'}
    print(f"Format: {fmt_name.get(fmt,'unknown')}\n")
    print(f"{'Team':>5}  {'W':>3}  {'L':>3}  {'GP':>3}  ->  {'Proj W':>6}  {'Proj L':>6}")
    print("-" * 48)
    for team,(w,l) in zip(TEAMS, records):
        pw,pl = project(w,l)
        print(f"  {team}  {w:3d}  {l:3d}  {w+l:3d}  ->  {pw:6d}  {pl:6d}")

    print()
    if input("Apply projection? (yes/no): ").strip().lower() not in ('yes','y'):
        print("Cancelled.")
        k.CloseHandle(h); input("\nPress Enter to exit..."); sys.exit(0)

    # Re-read fresh before writing
    fresh = read_small(h, host_base + gc_offset, 120)
    _, fmt, records = checked_block(fresh, 0, season_games)
    if not fmt:
        print("\nERROR: the standings changed or moved: nothing written.")
        k.CloseHandle(h); input("\nPress Enter to exit..."); sys.exit(1)
    patch = build_patch(fmt, fresh, 0, records)

    print()
    print("Writing standings...")
    ok = write_bytes(h, host_base + gc_offset, patch)
    print(f"  {'OK' if ok else 'FAILED'} -> {hex(active_base+gc_offset)}")
    k.CloseHandle(h)

    print()
    if ok:
        print("=" * 55)
        print("  SUCCESS!")
        print("=" * 55)
        print()
        print("In the game:")
        print("  1. Advance season to trigger playoffs")
        print("  2. Save dynasty normally from within the game")
    else:
        print("Write failed - try running as Administrator.")

    input("\nPress Enter to exit...")


if __name__ == "__main__":
    main()
