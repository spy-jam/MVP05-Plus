// Dynasty games played in MVP 06. (docs/DYNASTY-06.md)
// On the dynasty's Play/Sim screen (0x500770, its state at +0x1AC: 1 Play/Manage, 3 Quick Sim) your game is set up as the
// game does it (0x1D1910), written to a file for MVP 06, and played there. Its box score then goes into the match in
// place of a simulated one: the screen takes its Quick Sim way (0x4A3930: set up, step (0x1A92A0) until it's over, record
// (0x1D0550)), so the season, the standings, the news and the players are 05's to work out, as after any game.
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#endif

#include "app/app.h"
#include "audio/audio.h"
#include "core/log.h"
#include "kernel/kernel.h"
#include "kernel/memory.h"
#include "xdk/hle.h"

namespace {
namespace fs = std::filesystem;
using kernel::R32;
constexpr uint32_t kDatabase = 0x657288, kDynasty = 0x6572A0, kMatch = 0x65727C;
constexpr uint32_t kTeam = 0xE4C, kRuns = 0x1A4, kOrg = 0x190, kPitchers = 0x228, kOrder = 0x2A8, kRoster = 0x3D8, kEntry = 0x34;
constexpr uint32_t kStats = kRoster + 0x514;  // this game's: seven tables, their records at +0x24
constexpr uint32_t kTables[7] = {0, 0x30, 0x60, 0x88, 0xB0, 0xD8, 0x100}, kRecord[7] = {12, 4, 4, 12, 12, 12, 12};
constexpr uint32_t kPlaces = 0x174, kBats = 0x184;  // (roster places: the pitcher, catcher .. right fielder, DH; the order)
constexpr uint32_t kInning = 0x1C98, kOuts = 0x1C99, kTop = 0x1C9E;

bool g_away = false;       // you play the visitors
bool g_result = false;     // played.bin is this match's: it goes in

uint32_t Match() { const uint32_t m = R32(kMatch); return m ? R32(m + 8) : 0; }
uint32_t Teams() { const uint32_t t = Match(); return t ? R32(t + 0x14) : 0; }
fs::path Dir() { return app::ExeDir() / "mvp06"; }

uint32_t Call(X86Context& ctx, uint32_t self, uint32_t fn, std::initializer_list<uint32_t> args) {
    const uint32_t ecx = ctx.ecx, edx = ctx.edx, eax = ctx.eax;
    ctx.ecx = self;
    const uint32_t r = kernel::CallGuest(ctx, fn, args);
    ctx.ecx = ecx, ctx.edx = edx, ctx.eax = eax;
    return r;
}

void Hex(std::ostream& f, uint32_t at, uint32_t n) {
    static const char* d = "0123456789abcdef";
    const uint8_t* p = static_cast<const uint8_t*>(kernel::HostPtr(at));
    for (uint32_t i = 0; i < n; ++i) f << d[p[i] >> 4] << d[p[i] & 15];
}

bool Write(X86Context& ctx) {
    const uint32_t teams = Teams(), db = R32(kDatabase), esp = ctx.esp;
    if (!teams || !db) return false;
    std::error_code e;
    fs::create_directories(Dir(), e);
    fs::remove(Dir() / "played.bin", e);
    ctx.esp -= 0x80;
    const uint32_t text = ctx.esp + 0x20;
    std::ostringstream f;
    f << "date " << Call(ctx, db, 0x1AE100, {0, 0}) << "\nside " << (g_away ? 1 : 0) << "\n";
    for (uint32_t s = 0; s < 2; ++s) {  // (the home club first)
        const uint32_t t = teams + kTeam * s;
        f << "team " << std::hex << R32(t + kOrg) << std::dec << "\nplaces ";
        Hex(f, t + kPlaces, 10);
        f << "\norder ";
        Hex(f, t + kBats, 9);
        f << "\n";
        for (uint32_t i = 0; i < 25; ++i) {
            const uint32_t k = R32(t + kRoster + kEntry * i);
            if (!k || k == 0xFFFFFFFF) return ctx.esp = esp, false;  // (the lineups are by place in the 25)
            f << "man " << std::hex << k << std::dec;
            for (uint32_t which : {0u, 1u}) {
                kernel::W32(text, 0);
                Call(ctx, db, 0x1AC8C0, {which, k, text});
                const char* c = static_cast<const char*>(kernel::HostPtr(text));
                f << "|" << std::string(c, strnlen(c, 20));
            }
            f << "|";
            for (uint32_t n = 0; n < 0x40; ++n) f << int(Call(ctx, db, 0x1AC890, {n, k})) << ",";
            for (uint32_t h : {0u, 1u}) {  // (against left-handers, then right-)
                f << "|";
                for (uint32_t n = 0; n < 0x20; ++n) f << int(Call(ctx, db, 0x1ACA50, {n, k, h})) << ",";
            }
            f << "|";
            for (uint32_t n = 0; n < 0x20; ++n) f << int(Call(ctx, db, 0x1ACAB0, {n, k})) << ",";
            f << "\n";
        }
    }
    ctx.esp = esp;
    std::ofstream(Dir() / "game.txt", std::ios::binary) << f.str();
    return true;
}
}  // namespace

namespace {
// MVP 06's box score into the match, as if it had just been played here
bool Read() {
    std::ifstream f(Dir() / "played.bin", std::ios::binary);
    std::stringstream all;
    all << f.rdbuf();
    const std::string b = all.str();
    constexpr size_t kMan = 8 + 68, kSide = 128 + 25 * kMan + 0x2400;
    if (b.size() != 8 + 12 + 2 * kSide || b.compare(0, 8, "MVP06DG1")) return false;
    const auto word = [&](size_t at) { uint32_t v; std::memcpy(&v, b.data() + at, 4); return v; };
    const uint32_t teams = Teams();
    int found = 0;
    for (uint32_t s = 0; s < 2; ++s) {
        const uint32_t t = teams + kTeam * s;
        const size_t from = 20 + kSide * s;
        std::memcpy(kernel::HostPtr(t + kRuns), b.data() + from, 128);
        // his club as MVP 06 has it (docs/DYNASTY-06.md): who pitched, who batted, who's where at the end
        const size_t club = from + 128 + 25 * kMan;
        std::map<uint32_t, uint32_t> here;  // (his key there: here)
        for (uint32_t i = 0; i < 25; ++i) here[word(club + 0x58C + 0x3C * i)] = word(from + 128 + kMan * i);
        const auto of = [&](size_t at) { const auto it = here.find(word(at)); return it == here.end() ? 0 : it->second; };
        const auto byte = [](uint32_t at) { return static_cast<uint8_t*>(kernel::HostPtr(at)); };
        uint32_t pitched = 0, inning = 0;
        for (uint32_t i = 0; i < 16; ++i) {
            const uint32_t k = of(club + 0x1EC + 16 * i), to = t + kPitchers + 8 * i;
            kernel::W32(to, k);
            kernel::W32(to + 4, k ? word(club + 0x1EC + 16 * i + 4) & 0x00FFFF00 : 0);  // (the inning he left in, the lead)
            if (!k) continue;
            *byte(to + 4) = static_cast<uint8_t>(inning);  // (he came in as the last one left)
            inning = *byte(to + 5);
            pitched = i + 1;
        }
        std::vector<std::array<uint32_t, 3>> bats;  // his place in the order, his key, his position; a substitute after
        for (uint32_t i = 0; i < 25; ++i) {
            const size_t at = club + 0x380 + 16 * i;
            if (const uint32_t k = of(at)) bats.push_back({word(at + 4) & 255, k, word(at + 8)});
            else break;
        }
        // (MVP 06 puts a new pitcher over the one who started, when they bat: he's still in the box score)
        for (uint32_t i = 0; i < 9; ++i) {
            const uint32_t slot = *byte(t + kBats + i);
            if (slot >= 25) continue;
            const uint32_t k = R32(t + kRoster + kEntry * slot);
            if (std::none_of(bats.begin(), bats.end(), [&](const auto& x) { return x[1] == k; }))
                bats.insert(bats.begin(), {i, k, *byte(t + kPlaces) == slot ? 0u : 0xFFFFFFFFu});
        }
        if (bats.size() > 25) bats.resize(25);
        std::stable_sort(bats.begin(), bats.end(), [](const auto& x, const auto& y) { return x[0] < y[0]; });
        for (uint32_t i = 0; i < 25; ++i) {
            const bool is = i < bats.size();
            kernel::W32(t + kOrder + 12 * i, is ? bats[i][1] : 0);
            kernel::W32(t + kOrder + 12 * i + 4, 0);
            kernel::W32(t + kOrder + 12 * i + 8, is ? bats[i][2] : 0xFFFFFFFF);
        }
        *byte(t + kRuns + 0x81) = static_cast<uint8_t>(pitched);
        *byte(t + kRuns + 0x82) = static_cast<uint8_t>(bats.size());
        std::memcpy(kernel::HostPtr(t + kPlaces), b.data() + club + 0x88, 10);
        std::memcpy(kernel::HostPtr(t + kBats), b.data() + club + 0x98, 9);
        for (uint32_t i = 0; i < 25; ++i) {
            const size_t man = from + 128 + kMan * i;
            for (uint32_t j = 0; j < 25; ++j) {
                if (R32(t + kRoster + kEntry * j) != word(man) || !word(man)) continue;
                kernel::W32(t + kRoster + kEntry * j + 4, word(man + 4));
                std::memcpy(kernel::HostPtr(t + kRoster + kEntry * j + 12), b.data() + club + 0x58C + 0x3C * i + 12, 10);  // (innings by position)
                size_t at = man + 8;
                for (uint32_t n = 0; n < 7; at += kRecord[n++])
                    std::memcpy(kernel::HostPtr(R32(t + kStats + kTables[n] + 0x24) + kRecord[n] * j), b.data() + at, kRecord[n]);
                ++found;
            }
        }
    }
    *static_cast<uint8_t*>(kernel::HostPtr(teams + kInning)) = uint8_t(word(8));
    *static_cast<uint8_t*>(kernel::HostPtr(teams + kOuts)) = uint8_t(word(12));
    *static_cast<uint8_t*>(kernel::HostPtr(teams + kTop)) = uint8_t(word(16));
    *static_cast<uint8_t*>(kernel::HostPtr(R32(0x6572A0) + 0x68)) = 1;  // there's a game to show (the first step's, which finds it over)
    LOGR("play06: the box score's in (%d of 50 men), pitcher %X batter %X at %X", found, R32(teams + kPitchers), R32(teams + kOrder), teams);
    return found == 50;
}

// What the Launcher keeps in mvp06/folder.txt: the MVP06-Plus to play in ("" when it's off)
fs::path Folder() {
    std::ifstream f(Dir() / "folder.txt", std::ios::binary);
    std::string t;
    std::getline(f, t);
    while (!t.empty() && (t.back() == '\r' || t.back() == ' ')) t.pop_back();
    return fs::path(std::u8string(t.begin(), t.end()));
}

// The match played there, by its Launcher (MVP06-Plus-Launcher.exe --dynasty-game <folder>, which makes the clubs, starts the
// game and waits for it). This window steps aside, without its sound.
enum class How { kPlayed, kQuit, kNot };
How Play(const fs::path& there) {
    const auto text = [](const fs::path& p) { const auto s = p.u8string(); return std::string(s.begin(), s.end()); };
    std::ofstream(Dir() / "assets.txt", std::ios::binary) << text(app::ExeDir() / "assets");
    std::error_code e;
    fs::remove(Dir() / "error.txt", e);
    fs::remove(Dir() / "played.bin", e);  // (the last game's)
    const float gain = audio::g_output_gain.exchange(0.0f);
    bool started = false;
    if (const char* with = std::getenv("PLAY06")) {  // (for tests: a command that's given the folder)
        std::system((std::string(with) + " \"" + text(Dir()) + "\"").c_str());
        started = true;
    }
#if defined(_WIN32) && !defined(XBE_UWP)
    else {
        const fs::path launcher = there / "MVP06-Plus-Launcher.exe";
        std::wstring line = L"\"" + launcher.wstring() + L"\" --dynasty-game \"" + Dir().wstring() + L"\"";
        STARTUPINFOW si{sizeof(si)};
        PROCESS_INFORMATION pi{};
        if (CreateProcessW(launcher.c_str(), line.data(), nullptr, nullptr, FALSE, 0, nullptr, there.c_str(), &si, &pi)) {
            started = true;
            const HWND window = static_cast<HWND>(app::Window());
            AllowSetForegroundWindow(pi.dwProcessId);
            ShowWindowAsync(window, SW_MINIMIZE);
            WaitForSingleObject(pi.hProcess, INFINITE);
            CloseHandle(pi.hThread);
            CloseHandle(pi.hProcess);
            ShowWindowAsync(window, SW_RESTORE);
            SetForegroundWindow(window);
        }
    }
#endif
    audio::g_output_gain = gain;
    if (fs::exists(Dir() / "played.bin", e)) return How::kPlayed;
    std::string why;
    if (std::ifstream f(Dir() / "error.txt", std::ios::binary); f) std::getline(f, why);
    if (!started) why = "MVP06-Plus-Launcher.exe couldn't be started";
    if (why.empty()) return How::kQuit;
    LOGE("play06: not played: %s", why.c_str());
    const std::u8string u(why.begin(), why.end());
    app::Alert((L"This game can't be played in MVP 06: " + fs::path(u).wstring() + L".\n\nIt's played here instead.").c_str(), false);
    return How::kNot;
}
}  // namespace

// a menu's button: (its event, the screen). On Play or Sim (0x4D3C70), PLAY goes to MVP 06, then on as SIM. A game quit
// there before its end leaves the screen as it is
X86_EXTERN_FUNC(__imp__sub_0020E330);
X86_FUNC(sub_0020E330) {
    const uint32_t name = R32(ctx.esp + 4);
    if (R32(ctx.esp) == 0x4D3D87 && name && Teams() && !std::strcmp(static_cast<const char*>(kernel::HostPtr(name)), "PLAY") &&
        R32(R32(Match() + 0xC) + 0x84) == 0) {  // (the big league's: not a farm club's)
        const fs::path there = Folder();
        const uint32_t sides = R32(Match() + 0x10) + 0x70;
        g_away = R32(sides) == 0xFFFFFFFF;
        g_result = false;
        if (!there.empty() && Write(ctx)) {
            const How how = Play(there);
            if (how == How::kQuit) return kernel::Return(ctx, 0, 2);
            if (how == How::kPlayed) {
                g_result = true;
                kernel::W32(sides, 0xFFFFFFFF), kernel::W32(sides + 4, 0xFFFFFFFF);  // (nobody's controller)
                std::memcpy(kernel::HostPtr(name), "SIM", 4);
            }
        }
    }
    __imp__sub_0020E330(ctx, base);
}

// a step of a simulated game: over at once when it's been played
X86_EXTERN_FUNC(__imp__sub_001A92A0);
X86_FUNC(sub_001A92A0) {
    if (g_result) {
        g_result = false;
        if (Teams() && Read()) {  // it's over, however many innings MVP 06 played
            ctx.eax = 1;
            ctx.esp += 4;
            return;
        }
    }
    __imp__sub_001A92A0(ctx, base);
}
