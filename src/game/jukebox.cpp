// The Jukebox with every song of music.txt on it (src/common/music.h). EA's list has nine rows, one for each of the
// player's nine places, and keeps which are on in nine bits of the options save. The screen has 16 rows drawn, ten of
// them showing at a time, so here those 16 are a window on music.txt's songs: near either end of the window the songs
// move along under it, and the highlight and the first row showing move back as far, so the list just scrolls on. A row
// turned on or off is music's to keep (music\off.txt). The nine places stay on, so the player keeps asking for songs,
// unless every song is off.
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "../common/music.h"
#include "kernel/kernel.h"
#include "kernel/memory.h"
#include "xdk/hle.h"

namespace {
using kernel::R32;
constexpr uint32_t kList = 0x184, kChoice = 0x90;  // the screen's list; an On/Off cell's "show this choice"
constexpr uint32_t kPlaces = 9, kState = 0xC, kOffState = 6, kCurrent = 0xA8;  // the player
constexpr uint32_t kRow = 0x68, kColumn = 0x6C, kFirst = 0x70;  // the list: the row and column chosen, the first showing
constexpr int kRows = 16, kNear = 3;  // the screen's rows; this close to either end of them, the songs move along
int g_top = 0;                        // the song on the first of them
bool g_moving = false;
std::vector<bool> g_before;  // the choices when the screen opened
bool g_telling = false;

uint32_t This(X86Context& ctx, uint32_t self, uint32_t fn, std::initializer_list<uint32_t> args) {
    uint32_t keep = ctx.ecx;
    ctx.ecx = self;
    uint32_t r = kernel::CallGuest(ctx, fn, args);
    ctx.ecx = keep;
    return r;
}
uint32_t Virtual(X86Context& ctx, uint32_t self, uint32_t at, std::initializer_list<uint32_t> args) {
    return This(ctx, self, R32(R32(self) + at), args);
}

// room in the game's memory for one row's text (the list keeps its own copy)
uint32_t Room(X86Context& ctx) {
    static uint32_t at = 0;
    if (!at) at = kernel::CallGuest(ctx, 0x2C6CB0, {0x200, 0});
    return at;
}
uint32_t Text(X86Context& ctx, std::u16string s) {
    if (s.size() > 0xFF) s.resize(0xFF);
    std::memcpy(kernel::HostPtr(Room(ctx)), s.c_str(), s.size() * 2 + 2);
    return Room(ctx);
}
uint32_t Text(X86Context& ctx, int n) {
    std::snprintf(static_cast<char*>(kernel::HostPtr(Room(ctx))), 16, "%d", n);
    return Room(ctx);
}

void ShowState(X86Context& ctx, uint32_t list, uint32_t row) {
    uint32_t cell = Virtual(ctx, list, 0x120, {row, 2});
    if (cell) cell = This(ctx, Virtual(ctx, cell, 0x7C, {0xB, 1}), 0xA6E10, {});
    if (cell) Virtual(ctx, cell, kChoice, {music::On(g_top + int(row)) ? 0u : 1u});
}

int Rows() { return std::min(music::Count(), kRows); }

void Fill(X86Context& ctx, uint32_t list) {
    for (uint32_t row = 0; row < uint32_t(Rows()); row++) {
        Virtual(ctx, list, 0xAC, {row, 0, Text(ctx, g_top + int(row) + 1), 4});
        Virtual(ctx, list, 0xB0, {row, 1, Text(ctx, music::Row(g_top + int(row))), 5});
        ShowState(ctx, list, row);
    }
}

// a row chosen: the songs moved along when it's near an end of the rows with more past it
void Follow(X86Context& ctx, uint32_t list) {
    const int row = int(R32(list + kRow)), first = int(R32(list + kFirst)), last = music::Count() - kRows;
    if (last <= 0 || row < 0) return;
    int by = 0, to = row;
    if (row >= kRows - kNear) to = row - (by = std::min(last - g_top, first));
    else if (row < kNear) to = row - (by = -std::min(g_top, std::max(0, kRows - 10 - first)));
    if (!by) return;
    g_top += by;
    g_moving = true;
    kernel::W32(list + kFirst, uint32_t(first - by));
    Virtual(ctx, list, 0x108, {uint32_t(to), R32(list + kColumn)});
    Virtual(ctx, list, 0x34, {0});
    Fill(ctx, list);
    Virtual(ctx, list, 0x34, {1});
    g_moving = false;
}

// the player told of the choices: on to another song when the one playing was turned off, quiet when all are
void Tell(X86Context& ctx, bool skip) {
    const uint32_t player = kernel::CallGuest(ctx, 0x15A220, {}), now = R32(player + kCurrent);
    const auto place = [&](uint32_t k, bool on) { This(ctx, player, 0x173580, {k, on}); };
    g_telling = true;
    const bool any = music::AnyOn();
    for (uint32_t k = 0; k < kPlaces && !any; k++)
        if (k != now) place(k, false);
    if (skip || !any) place(now, false);
    for (uint32_t k = 0; k < kPlaces && any; k++)
        if (R32(player + kState + 12 * k) == kOffState) place(k, true);
    g_telling = false;
}
}  // namespace

// a place turned on or off by the options save's nine bits: on while any song is
X86_EXTERN_FUNC(__imp__sub_00173580);
X86_FUNC(sub_00173580) {
    if (music::InUse() && !g_telling) kernel::W32(ctx.esp + 8, music::AnyOn());
    __imp__sub_00173580(ctx, base);
}

// the screen opens: a row for each song, its number, its names and On or Off
X86_EXTERN_FUNC(__imp__sub_004BB650);
X86_FUNC(sub_004BB650) {
    if (!music::InUse()) return __imp__sub_004BB650(ctx, base);
    const uint32_t self = ctx.ecx, list = R32(self + kList);
    g_before = music::All();
    g_top = 0;
    This(ctx, self, 0x1F8760, {});
    const uint16_t saved = kernel::G<uint16_t>(This(ctx, R32(0x657288), 0x1D5C00, {}) + 0xE);
    kernel::G<uint16_t>(self + 0x188) = saved;  // (the save's nine are left as they are)
    kernel::G<uint16_t>(self + 0x18A) = saved;
    kernel::G<uint8_t>(self + 0x180) = 0;
    const uint32_t bar = This(ctx, kernel::CallGuest(ctx, 0xAB4E0, {}), 0x203590, {0x5C38A4});
    This(ctx, bar, 0x1E66F0, {self});
    This(ctx, bar, 0x20CE60, {0});
    This(ctx, bar, 0x208820, {0, 0x1A0A, 1});
    Virtual(ctx, list, 0x138, {uint32_t(Rows()), 0});
    Virtual(ctx, list, 0x8, {});
    Virtual(ctx, list, 0x110, {1});
    Fill(ctx, list);
    Virtual(ctx, list, 0x34, {1});
    kernel::Return(ctx, 0, 0);
}

// a row chosen: the line below the list, "From the album: ..."
X86_EXTERN_FUNC(__imp__sub_004BB830);
X86_FUNC(sub_004BB830) {
    const uint32_t self = ctx.ecx, list = R32(self + kList);
    if (!music::InUse() || R32(ctx.esp + 4) != list) return __imp__sub_004BB830(ctx, base);
    if (g_moving) return kernel::Return(ctx, 0, 1);
    Follow(ctx, list);
    const int row = g_top + int(R32(list + kRow));
    const uint32_t line = This(ctx, Virtual(ctx, self, 0x78, {0x5D0BE8, 1}), 0xA6E10, {});
    const std::u16string album = R32(list + kRow) < uint32_t(kRows) && row < music::Count() ? music::Album(row) : std::u16string();
    if (!album.empty()) {
        std::u16string s;
        for (uint32_t at = This(ctx, R32(0x65729C), 0x1A3DB0, {0x3799}); kernel::G<char16_t>(at); at += 2)
            s += kernel::G<char16_t>(at);
        Virtual(ctx, line, 0x74, {Text(ctx, s + u" " + album)});
    }
    Virtual(ctx, line, 0x1C, {album.empty() ? 0u : 1u});
    kernel::Return(ctx, 0, 1);
}

// a row turned on or off
X86_EXTERN_FUNC(__imp__sub_004BB940);
X86_FUNC(sub_004BB940) {
    if (!music::InUse()) return __imp__sub_004BB940(ctx, base);
    const uint32_t self = ctx.ecx, row = R32(ctx.esp + 4);
    const int song = g_top + int(row);
    const bool on = !music::On(song);
    music::Set(song, on);
    Tell(ctx, !on && music::Playing(song));
    ShowState(ctx, R32(self + kList), row);
    This(ctx, kernel::CallGuest(ctx, 0x136C60, {}), 0x1737A0, {0xA3});
    kernel::Return(ctx, 0, 1);
}

// left without saving: the choices as they were
X86_EXTERN_FUNC(__imp__sub_004EAC00);
X86_FUNC(sub_004EAC00) {
    if (!music::InUse()) return __imp__sub_004EAC00(ctx, base);
    bool skip = false;
    for (size_t k = 0; k < g_before.size(); k++) skip |= music::Playing(int(k)) && !g_before[k];
    music::SetAll(g_before);
    Tell(ctx, skip);
    kernel::Return(ctx, 0, 0);
}
