// Batter Pitcher Duel, a mode EA left out: its screens, its scoreboard (INGAMEBPD) and its place in the menus' flow are on
// the disc, but nothing made the game or kept the score. One batter against one pitcher, no fielders: strikes, outs and
// strikeouts score for the pitcher, balls, hits and home runs for the batter, times how many he has had in a row (to 7),
// and the first to 5,000 (10,000 for the longer game in its options) wins.
// Pitcher Showdown, the other one, is further down.
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iterator>
#include <string>
#include <vector>

#include "core/log.h"
#include "kernel/kernel.h"
#include "kernel/memory.h"
#include "xdk/hle.h"

namespace {
using kernel::R32;
constexpr uint32_t kPitcherShowdown = 2, kDuel = 3;  // the setup's game types (+0x78)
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
uint32_t New(X86Context& ctx, uint32_t size) { return kernel::CallGuest(ctx, 0x2C6CB0, {size, 0}); }
uint32_t Text(X86Context& ctx, const std::string& s) {  // guest copies of short strings, the last 32
    static uint32_t buf = 0, k = 0;
    if (!buf) buf = New(ctx, 32 * 96);
    uint32_t at = buf + (k++ % 32) * 96;
    std::snprintf(static_cast<char*>(kernel::HostPtr(at)), 96, "%s", s.c_str());
    return at;
}
uint32_t Screen(X86Context& ctx, const char* name) {
    uint32_t mgr = R32(kernel::CallGuest(ctx, 0xAB4E0, {}) + 0xA0);
    return mgr ? This(ctx, mgr, 0x1F22E0, {Text(ctx, name)}) : 0;
}
uint32_t Part(X86Context& ctx, uint32_t screen, const std::string& path) {
    return screen ? Virtual(ctx, screen, 0x70, {Text(ctx, path)}) : 0;
}
void Say(X86Context& ctx, uint32_t part, const std::string& s) {
    if (part) Virtual(ctx, part, 0x6C, {Text(ctx, s)});
}
void Show(X86Context& ctx, uint32_t part, bool on) {
    if (part) Virtual(ctx, part, 0x1C, {on ? 1u : 0u});
}
void Play(X86Context& ctx, uint32_t screen, const char* animation) {
    uint32_t a = This(ctx, screen, 0x1E0FD0, {Text(ctx, animation)});
    if (!a) return;
    kernel::G<uint8_t>(a + 4) = 1;
    float t = float(R32(0x658258)) / 60.0f;
    std::memcpy(kernel::HostPtr(a + 0x18), &t, 4);
}
void Event(X86Context& ctx, const char* name) {
    This(ctx, kernel::CallGuest(ctx, 0xAB4E0, {}), 0x20E330, {Text(ctx, name), 0});
}
uint32_t MakeGame(X86Context& ctx, uint32_t setup, uint32_t type, uint32_t heap, uint32_t flag) {
    uint32_t p = New(ctx, 0x790);
    This(ctx, p, 0xDC230, {setup, type, heap, flag});
    kernel::G<uint8_t>(p + 0x558) = 1;
    This(ctx, R32(0x659E24), 0x266CA0, {p});
    return p;
}

uint32_t SetupType() {
    uint32_t setup = R32(0x65727C) ? R32(R32(0x65727C) + 8) : 0;
    return setup && R32(setup + 0x10) ? R32(R32(setup + 0x10) + 0x78) : 0;
}
bool CutMode() { return SetupType() == kDuel || SetupType() == kPitcherShowdown; }

char result[64];       // for the end menu
bool restarting = false;
// The starting line-up a rematch puts back (0x1BC500 reads it): from the one just set
void KeepLineup(X86Context& ctx, uint32_t team) {
    This(ctx, team + 0xD68, 0x1B1CD0, {team + 0x15C});
    std::memcpy(kernel::HostPtr(team + 0xD9C), kernel::HostPtr(team + 0x190), 15);
    std::memcpy(kernel::HostPtr(team + 0xDB0), kernel::HostPtr(team + 0x1A4), 0x80);
}
struct Side {
    int points = 0, streak = 0;
};
struct {
    uint32_t game = 0, hud = 0;
    Side pitcher, batter;
    int target = 5000, balls = 0, strikes = 0;
    uint32_t frame = 0, clear_at = 0, over_at = 0, out_at = 0;
    uint32_t hit_at = 0, land_at = 0, bounced = 0, contact = 0;  // a ball in play: the frames of the contact and of the first landing
    bool deep = false;
    const char* fell = nullptr;        // what the landing makes it, nullptr = an out
    bool dirty = true, over = false;
} duel;

const char* const kArt[] = {"BATTER/HOMERUN/P1HOMERUN", "BATTER/HOMERUN/P1HOMERUN1", "BATTER/BALL/P1BALL",
                            "BATTER/STRIKE/P1STRIKE", "PITCHER/STRIKE/P1STRIKE"};
void ClearArt(X86Context& ctx) {
    for (const char* a : kArt) Show(ctx, Part(ctx, duel.hud, std::string("HRGAMEPLAY/") + a), false);
    Show(ctx, Part(ctx, duel.hud, "HRGAMEPLAY/P1HELP"), false);
}
void Award(X86Context& ctx, bool to_batter, int points, const char* what) {
    if (duel.over) return;
    Side &s = to_batter ? duel.batter : duel.pitcher, &o = to_batter ? duel.pitcher : duel.batter;
    o.streak = 0;
    s.streak = std::min(s.streak + 1, 7);
    s.points += points * s.streak;
    ClearArt(ctx);
    char t[64];
    std::snprintf(t, sizeof t, "%s +%d", what, points * s.streak);
    Say(ctx, Part(ctx, duel.hud, "HRGAMEPLAY/P1HELP/TX1"), t);
    Show(ctx, Part(ctx, duel.hud, "HRGAMEPLAY/P1HELP"), true);
    duel.clear_at = duel.frame + 150;
    duel.dirty = true;
    LOGR("duel: %s, pitcher %d batter %d", t, duel.pitcher.points, duel.batter.points);
    if (s.points >= duel.target) {
        duel.over = true;
        duel.over_at = duel.frame + 240;
        This(ctx, R32(0x657E6C), 0x1EE220, {to_batter ? 1u : 0u});
        Say(ctx, Part(ctx, duel.hud, "HRGAMEPLAY/P1HELP/TX1"), to_batter ? "The batter wins" : "The pitcher wins");
        duel.clear_at = 0;
        std::snprintf(result, sizeof result, "%s wins %d - %d", to_batter ? "Batter" : "Pitcher", s.points, o.points);
        LOGR("duel: over");
    }
}

// A ball in play. The Duel has no fielders, so the game never calls anything but a home run: the first landing decides.
void Landed(X86Context& ctx) {
    uint32_t ball = This(ctx, duel.game, 0xB9BE0, {});
    if (!duel.hit_at || duel.land_at || !ball) return;
    duel.land_at = duel.frame;
    uint32_t feet = R32(ball + 0x4A4);
    float height = kernel::G<float>(ball + 0x64) / 12, seconds = float(duel.frame - duel.hit_at) / 60;
    bool wall = height > 6 && feet > 250;
    duel.deep = feet > 290;
    duel.fell = nullptr;
    if (feet >= 390) duel.fell = "Triple";
    else if (feet >= 345 || wall) duel.fell = "Double";
    else if (feet >= 130 && seconds < 2.2f) duel.fell = "Single";
    LOGR("duel: landed %u feet, height %.1f, %.1f s: %s", feet, height, seconds, duel.fell ? duel.fell : "out");
}
void Resolve(X86Context& ctx) {
    if (!duel.hit_at) return;
    duel.hit_at = duel.land_at = 0;
    uint32_t gs = R32(R32(duel.game + 0x6F4) + 0x14);
    kernel::G<uint8_t>(gs + 0x1C9A) = kernel::G<uint8_t>(gs + 0x1C9B) = 0;  // the next at bat
    Award(ctx, duel.fell != nullptr, 200, duel.fell ? duel.fell : "Out");
    duel.fell = nullptr;
}

// the names, positions and the pitcher's pitches
uint32_t Player(X86Context& ctx, uint32_t g, uint32_t team, uint32_t index) { return This(ctx, g, 0xB9670, {team, index}); }
// the pitcher's pitches, on the buttons at this side of the screen (nothing else fills them for these two)
void Pitches(X86Context& ctx, uint32_t gs, const char* side) {
    const uint32_t row = This(ctx, gs, 0x1A5BD0, {kernel::G<uint8_t>(gs + 0x174), 1}) & 0xFF, hud = Screen(ctx, side);
    for (uint32_t i = 0; hud && i < 5; i++) {
        std::string at = std::string("PITCHTYPES/PITCH") + char('1' + i) + (i == 4 ? "/XBOX" : "");
        uint32_t list = Part(ctx, hud, at + "/PITCH"), type = i ? Virtual(ctx, gs + 0xC64, 0x10, {1 + 5 * i, row}) : 15;
        Show(ctx, Part(ctx, hud, at + "/METER"), false);
        if (!list) continue;
        kernel::CallGuest(ctx, 0x1DEB20, {list});
        Virtual(ctx, list + 0xDC, 0x14, {type});
        if (i && !type) Show(ctx, list, false);
    }
}
void Introduce(X86Context& ctx) {
    uint32_t g = duel.game, h = duel.hud, gs = R32(R32(g + 0x6F4) + 0x14);
    This(ctx, 0, 0x22AFA0, {g, Part(ctx, h, "HRGAMEPLAY/BATTER")});
    uint32_t index = kernel::G<uint8_t>(gs + 0x174), pitcher = Player(ctx, g, 0, index);
    static uint32_t name = 0;
    if (!name) name = New(ctx, 256);
    if (pitcher) {
        kernel::CallGuest(ctx, 0x211A90, {name, pitcher, 1});
        if (uint32_t p = Part(ctx, h, "HRGAMEPLAY/PITCHER/PLAYER/NAME")) Virtual(ctx, p, 0x74, {name});
        uint32_t text = kernel::CallGuest(ctx, 0x1E02F0, {This(ctx, pitcher + 0x56C, 0x87790, {5})});
        if (uint32_t p = Part(ctx, h, "HRGAMEPLAY/PITCHER/PLAYER/POSITION")) Virtual(ctx, p, 0x6C, {text});
    }
    for (const char* side : {"HUDLEFT", "HUDRIGHT"}) Pitches(ctx, gs, side);
}
void DrawDuel(X86Context& ctx) {
    uint32_t h = duel.hud;
    char t[32];
    std::snprintf(t, sizeof t, "%d-%d", duel.balls, duel.strikes);
    Say(ctx, Part(ctx, h, "HRGAMEPLAY/COUNTGROUP/COUNT"), t);
    struct { const char *group, *lights, *value, *bar; Side& s; } sides[2] = {
        {"HRGAMEPLAY/PITCHER", "STRIKEGROUP", "STRIKEGROUP/STRIKEVALUEP2/STRIKE1_VAL", "P2BAR", duel.pitcher},
        {"HRGAMEPLAY/BATTER", "MULTIPLIERGROUP", "MULTIPLIERGROUP/MULTIPLIERGRP/MULTIPLIER_VAL", "P1BAR", duel.batter}};
    for (auto& s : sides) {
        std::string g = std::string(s.group) + "/";
        std::snprintf(t, sizeof t, "%d", s.s.points);
        Say(ctx, Part(ctx, h, g + "SCORE/TOTALDISTANCE/TDISTANCENUN"), t);
        std::snprintf(t, sizeof t, "x%d", std::max(s.s.streak, 1));
        Say(ctx, Part(ctx, h, g + s.value), t);
        for (int i = 1; i <= 7; i++)
            if (uint32_t b = Part(ctx, h, g + s.lights + "/STRIKE" + char('0' + i))) Virtual(ctx, b, 0x34, {i <= s.s.streak});
        uint32_t bar = Part(ctx, h, g + "SCORE/TOTALDISTANCE/DISTANCEMETER/" + s.bar);
        if (bar) Virtual(ctx, bar, 0x2C, {uint32_t(104 * std::min(s.s.points, duel.target) / duel.target)});
    }
}

// The screen over the game is made anew after the pause menu; each time it comes the pads go to the game.
void Enter(X86Context& ctx) {
    kernel::W32(kernel::CallGuest(ctx, 0x20DDE0, {}) + 0x600, ~0u);  // nobody paused
    kernel::G<uint8_t>(R32(0x65A690) + 0x1C) = 0;
    kernel::CallGuest(ctx, 0x194A10, {});
    kernel::CallGuest(ctx, 0x194A30, {1});
    kernel::CallGuest(ctx, 0x1953D0, {});
    This(ctx, R32(0x657E6C), 0x1EE030, {});
}
void Leave(X86Context& ctx, uint32_t hud, uint32_t player) {  // and to the menus, for this player
    kernel::W32(kernel::CallGuest(ctx, 0x20DDE0, {}) + 0x600, player);
    This(ctx, hud, 0x1E54E0, {});
}
// Pitcher Showdown: two pitchers, a half of the screen and a game each, and the same batters. The first to 3, 6 or 9
// strikeouts wins. The game has it all, new batters included, but for the scoreboard (INGAMEPRS), which nothing fills.
struct Half {
    uint32_t game = 0, gs = 0, player = 0, clear_at = 0;
    int outs = 0, balls = -1, strikes = -1;  // (outs: by strikeout)
    bool dirty = true;
};
struct {
    uint32_t made[2] = {}, hud = 0, frame = 0, over_at = 0;
    Half half[2];
    int target = 3;
    bool on = false, over = false;
} showdown;

void HalfSays(X86Context& ctx, int i, const char* what) {
    const std::string at = i ? "HRGAMEPLAY/P2HELP" : "HRGAMEPLAY/P1HELP";
    Say(ctx, Part(ctx, showdown.hud, at + (i ? "/TX2" : "/TX1")), what);
    Show(ctx, Part(ctx, showdown.hud, at), what[0] != 0);
    showdown.half[i].clear_at = what[0] && !showdown.over ? showdown.frame + 120 : 0;
}
std::string PitcherName(X86Context& ctx, const Half& h) {
    static uint32_t name = 0;
    if (!name) name = New(ctx, 256);
    const uint32_t pitcher = Player(ctx, h.game, 0, kernel::G<uint8_t>(h.gs + 0x174));
    if (!pitcher) return "The pitcher";
    kernel::CallGuest(ctx, 0x211A90, {name, pitcher, 1});
    std::string s;
    for (uint32_t a = name; s.size() < 40; a += 2)  // (two bytes a letter)
        if (const uint16_t c = kernel::G<uint16_t>(a)) s += c < 0x100 ? char(c) : '?';
        else break;
    return s;
}
void DrawHalf(X86Context& ctx, int i) {
    Half& h = showdown.half[i];
    const std::string at = i ? "HRGAMEPLAY/PLAYER2/" : "HRGAMEPLAY/PLAYER1/";
    const uint32_t hud = showdown.hud;
    char t[32];
    This(ctx, 0, 0x22AFA0, {h.game, Part(ctx, hud, at.substr(0, at.size() - 1))});
    std::snprintf(t, sizeof t, "%d-%d", h.balls, h.strikes);
    Say(ctx, Part(ctx, hud, at + "COUNTGROUP/COUNT"), t);
    for (int n : {3, 6, 9}) {
        const std::string lights = at + "STRIKEGROUP/STRIKEOUTS" + char('0' + n);
        Show(ctx, Part(ctx, hud, lights), n == showdown.target);
        for (int k = 1; k <= n && n == showdown.target; k++)
            if (uint32_t b = Part(ctx, hud, lights + "/STRIKE" + char('0' + k))) Virtual(ctx, b, 0x34, {k <= h.outs});
    }
}
void DressShowdown(X86Context& ctx) {  // what Home Run Showdown's scoreboard, which this one was made from, leaves in it
    const uint32_t hud = showdown.hud;
    for (const char* part : {"RESULTP1", "RESULTP2", "HRDMATCHUP", "HRGAMEPLAY/P1HELP", "HRGAMEPLAY/P2HELP"}) Show(ctx, Part(ctx, hud, part), false);
    char t[24];
    std::snprintf(t, sizeof t, "First to %d", showdown.target);
    Say(ctx, Part(ctx, hud, "HRGAMEPLAY/BRANDING/AVGTEXT"), t);
    for (int i : {0, 1}) {
        const std::string at = i ? "HRGAMEPLAY/PLAYER2/" : "HRGAMEPLAY/PLAYER1/";
        for (const char* part : {"HOMERUN", "STRIKE", "WALK", "ZONEGROUP", "SCORE", "PLAYER/AVG", "STRIKEGROUP/STRIKEVALUEP1", "STRIKEGROUP/STRIKEVALUEP2"}) Show(ctx, Part(ctx, hud, at + part), false);
        Pitches(ctx, showdown.half[i].gs, i ? "HUDRIGHT" : "HUDLEFT");
        showdown.half[i].dirty = true;
    }
}
void ShowdownEvent(X86Context& ctx, uint32_t gs, uint32_t e) {
    const int i = gs == showdown.half[1].gs;
    Half& h = showdown.half[i];
    if (h.gs != gs || showdown.over) return;
    h.dirty = true;
    if (e == 0x41) HalfSays(ctx, i, "Strike");
    else if (e == 0x45) HalfSays(ctx, i, "Foul");
    else if (e == 0x48) HalfSays(ctx, i, h.balls >= 3 ? "Walk" : "Ball");
    else if (e == 0x7D) HalfSays(ctx, i, "Home run");
    else if (e == 0x40) {
        h.outs++;
        HalfSays(ctx, i, "Strikeout");
        LOGR("showdown: strikeouts %d - %d", showdown.half[0].outs, showdown.half[1].outs);
        if (h.outs < showdown.target) return;
        showdown.over = true;
        showdown.over_at = showdown.frame + 240;
        for (int k : {0, 1}) {
            const std::string at = k ? "RESULTP2" : "RESULTP1";
            Show(ctx, Part(ctx, showdown.hud, at), true);
            Say(ctx, Part(ctx, showdown.hud, at + "/TX1"), k == i ? "WINNER!" : "LOSER!");
        }
        This(ctx, R32(0x657E6C), 0x1EE220, {0});
        std::snprintf(result, sizeof result, "%s wins %d - %d", PitcherName(ctx, h).c_str(), h.outs, showdown.half[!i].outs);
    }
}
void ShowdownFrame(X86Context& ctx) {
    const uint32_t hud = Screen(ctx, "INGAMEPRS");
    if (!showdown.on) {
        if (!hud) return;
        const uint32_t made[2] = {showdown.made[0], showdown.made[1]};
        showdown = {};
        result[0] = 0;
        showdown.on = true;
        for (int i : {0, 1}) {
            showdown.made[i] = showdown.half[i].game = made[i];
            showdown.half[i].gs = R32(R32(made[i] + 0x6F4) + 0x14);
            for (uint32_t team : {0u, 0xE4Cu}) KeepLineup(ctx, showdown.half[i].gs + team);  // (for a rematch)
        }
        const uint32_t option = R32(R32(R32(made[0] + 0x6F4) + 0x10) + 0x160);
        showdown.target = option < 3 ? 3 * int(option) + 3 : 3;
        LOGR("showdown: started, first to %d", showdown.target);
    }
    if (hud != showdown.hud) {
        showdown.hud = hud;
        if (hud) {
            Enter(ctx);
            DressShowdown(ctx);
        }
    }
    if (!hud) return;
    showdown.frame++;
    if (showdown.over_at && showdown.frame >= showdown.over_at) {
        showdown.over_at = 0;
        Leave(ctx, hud, 0);
        Event(ctx, "GAMEOVER");
        return;
    }
    for (int i : {0, 1}) {
        Half& h = showdown.half[i];
        const int strikes = kernel::G<uint8_t>(h.gs + 0x1C9A), balls = kernel::G<uint8_t>(h.gs + 0x1C9B);
        if (h.clear_at && showdown.frame >= h.clear_at) HalfSays(ctx, i, "");
        if (strikes == h.strikes && balls == h.balls && !h.dirty) continue;
        h.strikes = strikes;
        h.balls = balls;
        h.dirty = false;
        DrawHalf(ctx, i);
    }
}

void DuelFrame(X86Context& ctx, uint32_t g) {
    uint32_t hud = Screen(ctx, "INGAMEBPD");
    if (duel.game != g) {
        if (!hud) return;
        duel = {};
        duel.game = g;
        result[0] = 0;
        duel.target = R32(R32(R32(g + 0x6F4) + 0x10) + 0x16C) == 1 ? 10000 : 5000;
        LOGR("duel: started");
    }
    if (hud != duel.hud) {
        duel.hud = hud;
        if (hud) {
            Enter(ctx);
            Introduce(ctx);
            ClearArt(ctx);
            duel.dirty = true;
        }
    }
    if (!hud) return;
    uint32_t gs = R32(R32(g + 0x6F4) + 0x14);
    int strikes = kernel::G<uint8_t>(gs + 0x1C9A), balls = kernel::G<uint8_t>(gs + 0x1C9B);
    duel.frame++;
    if (duel.clear_at && duel.frame >= duel.clear_at) {
        duel.clear_at = 0;
        ClearArt(ctx);
    }
    // a deep one can still be called a home run
    if (duel.land_at && duel.frame >= duel.land_at + (duel.deep ? 240 : 50)) Resolve(ctx);
    if (duel.over_at && duel.frame >= duel.over_at) {
        duel.over_at = 0;
        Leave(ctx, hud, 0);
        Event(ctx, "GAMEOVER");
    }
    if (balls != duel.balls || strikes != duel.strikes) {
        duel.balls = balls;
        duel.strikes = strikes;
        duel.dirty = true;
    }
    if (duel.dirty) {
        duel.dirty = false;
        DrawDuel(ctx);
    }
}
}  // namespace

// The games made: the Duel's one here; the Showdown's two are Home Run Showdown's (1 in the setup: its two halves of the
// screen, each a game with a copy of the setup), made as the pitchers' kind (3).
bool g_showdown = false;
X86_EXTERN_FUNC(__imp__sub_000DC230);
X86_FUNC(sub_000DC230) {
    if (g_showdown && R32(ctx.esp + 8) == 2) {
        kernel::W32(ctx.esp + 8, 3);
        showdown.made[R32(ctx.esp + 16) & 1] = ctx.ecx;
    }
    __imp__sub_000DC230(ctx, base);
}
// Home Run Showdown's scoreboard code (thiscall: the games, how many) looks for its own screen: the plain one instead
X86_EXTERN_FUNC(__imp__sub_002025E0);
X86_EXTERN_FUNC(__imp__sub_002026B0);
X86_FUNC(sub_002025E0) { g_showdown ? __imp__sub_002026B0(ctx, base) : __imp__sub_002025E0(ctx, base); }
X86_EXTERN_FUNC(__imp__sub_0026ECC0);
X86_FUNC(sub_0026ECC0) {
    uint32_t game = R32(ctx.esp + 4), setup = R32(game + 0x10), type = R32(setup + 0x78);
    if (type == kPitcherShowdown) {
        kernel::W32(setup + 0x78, 1);
        g_showdown = true;
        __imp__sub_0026ECC0(ctx, base);
        g_showdown = false;
        kernel::W32(setup + 0x78, type);
        return;
    }
    if (type == kDuel) {
        This(ctx, game, 0x18D070, {uint32_t(ctx.esp * 2654435761u)});
        uint32_t games = New(ctx, 8);
        kernel::W32(games, MakeGame(ctx, game, 4, R32(0x5E06F0), 0));
        This(ctx, New(ctx, 0x448), 0x2026B0, {games, 1});
        kernel::W32(setup + 0x78, 2);
        __imp__sub_0026ECC0(ctx, base);
        kernel::W32(setup + 0x78, type);
        return;
    }
    __imp__sub_0026ECC0(ctx, base);
}

// (the last strike comes as a strike, a strikeout or both)
void Strikeout(X86Context& ctx) {
    if (duel.out_at && duel.frame < duel.out_at + 60) return;
    duel.out_at = duel.frame;
    Award(ctx, false, 300, "Strikeout");
}

// What each pitch came to, from the game's score keeper (0x1D0830, its own object at ecx, the state of the game at +0x14)
#define KEPT(address, body)                          \
    X86_EXTERN_FUNC(__imp__sub_##address);           \
    X86_FUNC(sub_##address) {                        \
        uint32_t gs = R32(ctx.ecx + 0x14);           \
        if (duel.game && gs) {                       \
            int strikes = kernel::G<uint8_t>(gs + 0x1C9A), balls = kernel::G<uint8_t>(gs + 0x1C9B); \
            (void)strikes, (void)balls;              \
            body                                     \
        }                                            \
        __imp__sub_##address(ctx, base);             \
    }
KEPT(001C8A10, strikes < 2 ? Award(ctx, false, 100, "Strike") : Strikeout(ctx);)
KEPT(001C88D0, if (strikes < 2) Award(ctx, false, 100, "Foul");)
KEPT(001C8980, if (balls < 3) Award(ctx, true, 100, "Ball");)
KEPT(001CED60, Award(ctx, true, 200, balls < 3 ? "Hit by pitch" : "Walk");)
KEPT(001C8E60, Strikeout(ctx);)
// a ball in play (0x635898's names): 3 to 7 outs, 8 to 11 hits
X86_EXTERN_FUNC(__imp__sub_001C1DD0);
X86_FUNC(sub_001C1DD0) {
    uint32_t r = R32(ctx.esp + 4);
    __imp__sub_001C1DD0(ctx, base);
    if (!duel.game) return;
    static const char* const kNames[] = {"Single", "Double", "Triple", "Home run"};
    if (r >= 8 && r <= 11) Award(ctx, true, r == 11 ? 300 : 200, kNames[r - 8]);
    else if (r == 1) Award(ctx, true, 200, "Error");
    else if (r >= 3 && r <= 7) Award(ctx, false, 200, "Out");
}
// The players chosen on the pick a player screen (0x5299B0, its Advance). For the Duel nothing puts them in the
// setup (it does for the other two types), so both clubs stayed empty.
X86_EXTERN_FUNC(__imp__sub_005299B0);
X86_FUNC(sub_005299B0) {
    uint32_t screen = ctx.ecx, setup = R32(R32(0x65727C) + 8);
    __imp__sub_005299B0(ctx, base);
    if (R32(R32(setup + 0x10) + 0x78) != kDuel) return;
    uint32_t fe = kernel::CallGuest(ctx, 0x20DDE0, {});
    uint32_t home = R32(screen + 0x5D8), road = R32(screen + 0x77C);
    uint32_t pitcher = R32(fe + 0x5DC), batter = R32(fe + 0x5D8);
    uint32_t gs = R32(setup + 0x14);
    This(ctx, gs, 0x1D0DE0, {home, road, pitcher, batter});
    for (uint32_t team : {gs, gs + 0xE4C}) KeepLineup(ctx, team);
}
X86_EXTERN_FUNC(__imp__sub_001C16C0);
X86_FUNC(sub_001C16C0) {  // a rematch starts
    __imp__sub_001C16C0(ctx, base);
    duel = {};
    restarting = false;
}
X86_EXTERN_FUNC(__imp__sub_0026A960);
X86_FUNC(sub_0026A960) {
    __imp__sub_0026A960(ctx, base);
    uint32_t scenes = R32(0x659E24), g = scenes ? R32(scenes + 8) : 0;
    if (restarting) return;
    const uint32_t type = g ? R32(g + 0x6F0) : 0;
    if (type == 4) DuelFrame(ctx, g);
    else duel.game = 0;
    if (type == 3 && showdown.made[0] && showdown.made[1]) ShowdownFrame(ctx);
    else showdown.on = false;
}

// A ball (0xD3060: the game, whether it keeps the path a hit one will take). Only real games and the batting and fielding
// mini games keep it (0xB9B5A), and without it the first ball hit by a player on the pad stops the game (0xB3F70).
X86_EXTERN_FUNC(__imp__sub_000D3060);
X86_FUNC(sub_000D3060) {
    const uint32_t g = R32(ctx.esp + 4);
    if (const uint32_t type = R32(g + 0x6F0); type == 3 || type == 4) kernel::W32(ctx.esp + 8, 1);
    __imp__sub_000D3060(ctx, base);
}

// the score keeper's events: 47 contact, 45 foul, 3F first landing (a ball
// chopped in front of the plate lands before its 47), 7D home run, 33 ready for the next pitch, 31 a new one
X86_EXTERN_FUNC(__imp__sub_001D0830);
X86_FUNC(sub_001D0830) {
    uint32_t e = R32(ctx.esp + 4);
    if (showdown.on) ShowdownEvent(ctx, R32(ctx.ecx + 0x14), e);
    if (duel.game) {
        if (e == 0x31) duel.hit_at = duel.land_at = duel.bounced = duel.contact = 0;
        else if (e == 0x04) duel.contact = duel.frame;
        else if (e == 0x47 && !duel.hit_at) {
            duel.hit_at = duel.contact ? duel.contact : duel.frame, duel.land_at = duel.bounced ? duel.frame : 0, duel.fell = nullptr, duel.deep = false;
        } else if (e == 0x45 || e == 0x7D) duel.hit_at = duel.land_at = 0;
        else if (e == 0x3F) duel.bounced = 1, Landed(ctx);
        else if (e == 0x33) Resolve(ctx);
    }
    __imp__sub_001D0830(ctx, base);
}

// Their flow names a pause menu that is not on the disc: the other mini games' does.
X86_EXTERN_FUNC(__imp__sub_00233190);
X86_FUNC(sub_00233190) {
    uint32_t name = R32(ctx.esp + 4);
    if (name && CutMode() && !std::strcmp(static_cast<const char*>(kernel::HostPtr(name)), "fes_ingamehrdpausemenu.fel"))
        kernel::W32(ctx.esp + 4, Text(ctx, "fes_igminipausemenu.fel"));
    __imp__sub_00233190(ctx, base);
}
// The other mini games load two more fonts, which that menu needs.
X86_EXTERN_FUNC(__imp__sub_0020E8F0);
X86_FUNC(sub_0020E8F0) {
    if (R32(ctx.esp + 4) != 3 || !CutMode()) return __imp__sub_0020E8F0(ctx, base);
    uint32_t setup = R32(R32(R32(0x65727C) + 8) + 0x10), type = R32(setup + 0x78);
    kernel::W32(setup + 0x78, 1);
    __imp__sub_0020E8F0(ctx, base);
    kernel::W32(setup + 0x78, type);
}
// Start: their screens have no code of their own to pause with
X86_EXTERN_FUNC(__imp__sub_001EFDA0);
X86_FUNC(sub_001EFDA0) {
    uint32_t player = R32(ctx.esp + 4), hud = duel.game ? Screen(ctx, "INGAMEBPD") : showdown.on ? Screen(ctx, "INGAMEPRS") : 0;
    if (!hud || duel.over || (showdown.on && showdown.over)) return __imp__sub_001EFDA0(ctx, base);
    Leave(ctx, hud, player);
    Event(ctx, "START");
    kernel::Return(ctx, 1, 1);
}
// The pause menu says which mode it is, the end menu who won.
X86_EXTERN_FUNC(__imp__sub_002186A0);
X86_FUNC(sub_002186A0) {
    uint32_t menu = ctx.ecx;
    __imp__sub_002186A0(ctx, base);
    if (!CutMode()) return;
    if (R32(menu + 0x140) != 1) Virtual(ctx, R32(menu + 0x13C), 0x168, {0, 0, 0});  // no options were made for them
    const char* mode = SetupType() == kDuel ? "Batter Pitcher Duel" : "Pitcher Showdown";
    bool end = R32(menu + 0x140) == 1 && result[0];
    if (uint32_t t = Virtual(ctx, menu, 0x80, {Text(ctx, "MODE"), 1})) Virtual(ctx, t, 0x6C, {Text(ctx, end ? result : mode)});
}
// The pause menu's rows (options, controller, rematch, quit; the end menu has the last two). Rematch sent an event
// for the other mini games only.
X86_EXTERN_FUNC(__imp__sub_00218AA0);
X86_FUNC(sub_00218AA0) {
    uint32_t menu = ctx.ecx;
    if (CutMode()) {
        uint32_t row = Virtual(ctx, R32(menu + 0x13C), 0xEC, {}) + (R32(menu + 0x140) == 1 ? 2 : 0);
        if (row == 2) {
            Virtual(ctx, menu, 0x13C, {1});
            kernel::W32(R32(0x65A690) + 0x18, 2);
            Event(ctx, "REMATCH");
            duel.game = 0;
            showdown.on = false;
            restarting = true;
            return kernel::Return(ctx, 0, 0);
        }
    }
    __imp__sub_00218AA0(ctx, base);
}

// Their row in Game Modes. A screen's layout is text (fes_gamemodes.fel), read here (0x1F0FF0, thiscall: the text), and a
// row's name is the event it sends: BPD is still in feflow.txt with everything after it. The row is Scenario's again, one
// lower, with EA's own words for it, and the frame around the rows is as much taller.
namespace {
constexpr int kRow = 25;
struct Mode { const char* event; int text; };  // (feeng.loc's names)
constexpr Mode kModes[] = {{"BPD", 706}, {"PSHOW", 705}};
constexpr int kMore = int(std::size(kModes));

std::string Moved(const std::string& line, int down, int taller) {  // "  SH:F5,1,0,x,y,w,h,...": the fourth and sixth numbers
    size_t at[8] = {}, n = 0;
    for (size_t i = line.find(','); i != std::string::npos && n < 8; i = line.find(',', i + 1)) at[n++] = i;
    if (n < 7) return line;
    const int y = std::atoi(line.c_str() + at[3] + 1), h = std::atoi(line.c_str() + at[5] + 1);
    return line.substr(0, at[3] + 1) + std::to_string(y + down) + line.substr(at[4], at[5] + 1 - at[4]) +
           std::to_string(h + taller) + line.substr(at[6]);
}
void Swap(std::string& s, const std::string& from, const std::string& to) {
    for (size_t i = s.find(from); i != std::string::npos; i = s.find(from, i + to.size())) s.replace(i, from.size(), to);
}

std::string WithDuel(const std::string& text) {
    std::vector<std::string> lines;
    for (size_t i = 0; i < text.size();) {
        size_t e = text.find('\n', i);
        if (e == std::string::npos) e = text.size();
        lines.push_back(text.substr(i, e - i));
        i = e + 1;
    }
    auto key = [](const std::string& l) {
        const size_t a = l.find_first_not_of(' ');
        return a == std::string::npos ? std::string() : l.substr(a, l.find(',') - a);
    };
    auto deep = [](const std::string& l) { return int(l.find_first_not_of(' ')); };
    bool any = false;
    for (size_t menu = 0; menu < lines.size(); menu++) {
        if (key(lines[menu]) != "GG:MENU") continue;
        // the first group in it, if it's Scenario's
        const size_t from = menu + 1;
        size_t to = from + 1;
        while (to < lines.size() && deep(lines[to]) > deep(lines[from])) to++;
        bool scenario = false;
        for (size_t i = from; i < to; i++) scenario |= key(lines[i]) == "BU:SCENARIO";
        const int last = std::atoi(lines[from].c_str() + lines[from].find('Y') + 1), n = last + 1;
        if (!scenario || key(lines[from]) != "GR:X0Y" + std::to_string(last)) continue;
        std::vector<std::string> row;  // (the lowest first, as the others are)
        for (int m = kMore; m-- > 0;)
            for (size_t i = from; i < to; i++) {
                const std::string event = kModes[m].event;
                std::string l = Moved(lines[i], kRow * (m + 1), 0);
                Swap(l, "GR:X0Y" + std::to_string(last), "GR:X0Y" + std::to_string(n + m));
                Swap(l, "FC:SCENBACK", "FC:" + event + "BACK");
                Swap(l, "BU:SCENARIO", "BU:" + event);
                Swap(l, "BU:SCEN1", "BU:" + event + "1");
                Swap(l, "TB:SCEN,", "TB:" + event + "T,");
                Swap(l, "TB:TB", "TB:" + event);
                Swap(l, ".ffn,1351,", ".ffn," + std::to_string(kModes[m].text) + ",");
                row.push_back(l);
            }
        const std::string grid = ",1," + std::to_string(n) + ",1," + std::to_string(n) + ",";
        Swap(lines[menu], grid, ",1," + std::to_string(n + kMore) + ",1," + std::to_string(n + kMore) + ",");
        // the frame: back to the start of this screen, its sides taller and its foot lower
        for (size_t i = menu; i-- > 0 && deep(lines[i]) > 0;) {
            const std::string k = key(lines[i]);
            if (k == "SH:F4" || k == "SH:F5" || k == "SH:F6" || k == "RT:RT2" || k == "SH:GRADIENT2") lines[i] = Moved(lines[i], 0, kRow * kMore);
            else if (k == "SH:F7" || k == "SH:F8" || k == "SH:F9") lines[i] = Moved(lines[i], kRow * kMore, 0);
        }
        lines.insert(lines.begin() + from, row.begin(), row.end());
        menu = from + row.size();
        any = true;
    }
    std::string out;
    for (auto& l : lines) out += l + "\n";
    return any ? out : std::string();
}
}  // namespace

X86_EXTERN_FUNC(__imp__sub_001F0FF0);
X86_FUNC(sub_001F0FF0) {
    const uint32_t at = R32(ctx.esp + 4);
    const char* text = at ? static_cast<const char*>(kernel::HostPtr(at)) : "";
    std::string with;
    if (std::strstr(text, "BU:HRDERBY,") && std::strstr(text, "BU:OWNERMODE,")) with = WithDuel(text);
    if (with.empty()) return __imp__sub_001F0FF0(ctx, base);
    const uint32_t mine = New(ctx, uint32_t(with.size()) + 0x400);
    std::memcpy(kernel::HostPtr(mine), with.c_str(), with.size() + 1);
    kernel::W32(ctx.esp + 4, mine);
    __imp__sub_001F0FF0(ctx, base);
    const uint32_t eax = ctx.eax;
    kernel::CallGuest(ctx, 0x2C6EC0, {mine});
    ctx.eax = eax;
}
