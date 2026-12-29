// Batter/Pitcher Duel and Pitcher Showdown (work in progress)
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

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
    uint32_t frame = 0, clear_at = 0, over_at = 0;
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
    uint32_t row = This(ctx, gs, 0x1A5BD0, {index, 1}) & 0xFF;
    for (const char* side : {"HUDLEFT", "HUDRIGHT"}) {
        uint32_t hud = Screen(ctx, side);
        for (uint32_t i = 0; hud && i < 5; i++) {
            std::string at = std::string("PITCHTYPES/PITCH") + char('1' + i) + (i == 4 ? "/XBOX" : "");
            uint32_t list = Part(ctx, hud, at + "/PITCH"), type = i ? Virtual(ctx, gs + 0xC64, 0x10, {1 + 5 * i, row}) : 15;
            LOGR("%s pitch %u type %u list %08X", side, i + 1, type, list);
            Show(ctx, Part(ctx, hud, at + "/METER"), false);
            if (!list) continue;
            kernel::CallGuest(ctx, 0x1DEB20, {list});
            Virtual(ctx, list + 0xDC, 0x14, {type});
            if (i && !type) Show(ctx, list, false);
        }
    }
}

void DrawDuel(X86Context& ctx) {
    uint32_t h = duel.hud, gs = R32(R32(duel.game + 0x6F4) + 0x14);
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
    (void)gs;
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
void DuelFrame(X86Context& ctx, uint32_t g) {
    uint32_t hud = Screen(ctx, "INGAMEBPD");
    if (duel.game != g) {
        if (!hud) return;
        duel = {};
        duel.game = g;
        result[0] = 0;
        duel.target = R32(R32(R32(g + 0x6F4) + 0x10) + 0x16C) == 1 ? 10000 : 5000;
        if (const char* e = getenv("CMTARGET")) duel.target = atoi(e);
        LOGR("duel: started");
    }
    if (hud != duel.hud) {
        duel.hud = hud;
        LOGR("duel: screen %08X class %08X", hud, hud ? R32(hud) : 0);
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

X86_EXTERN_FUNC(__imp__sub_0026ECC0);
X86_FUNC(sub_0026ECC0) {
    uint32_t game = R32(ctx.esp + 4), setup = R32(game + 0x10), type = R32(setup + 0x78);
    LOGR("game type %u", type);
    if (type == kDuel || type == kPitcherShowdown) {
        This(ctx, game, 0x18D070, {uint32_t(ctx.esp * 2654435761u)});
        uint32_t games = New(ctx, 8), n = 1;
        kernel::W32(games, MakeGame(ctx, game, type + 1, R32(0x5E06F0), 0));
        This(ctx, New(ctx, 0x448), 0x2026B0, {games, n});
        kernel::W32(setup + 0x78, 2);
        __imp__sub_0026ECC0(ctx, base);
        kernel::W32(setup + 0x78, type);
        return;
    }
    __imp__sub_0026ECC0(ctx, base);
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
KEPT(001C8A10, if (strikes < 2) Award(ctx, false, 100, "Strike");)
KEPT(001C88D0, if (strikes < 2) Award(ctx, false, 100, "Foul");)
KEPT(001C8980, if (balls < 3) Award(ctx, true, 100, "Ball");)
KEPT(001CED60, Award(ctx, true, 200, balls < 3 ? "Hit by pitch" : "Walk");)
KEPT(001C8E60, Award(ctx, false, 300, "Strikeout");)
// a ball in play (0x635898's names): 3 to 7 outs, 8 to 11 hits
X86_EXTERN_FUNC(__imp__sub_001C1DD0);
X86_FUNC(sub_001C1DD0) {
    uint32_t r = R32(ctx.esp + 4);
    __imp__sub_001C1DD0(ctx, base);
    if (!duel.game) return;
    LOGR("at bat result %u", r);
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
    if (g && R32(g + 0x6F0) == 4) DuelFrame(ctx, g);
    else duel.game = 0;
}

// the score keeper's events: 47 contact, 45 foul, 3F first landing (a ball
// chopped in front of the plate lands before its 47), 7D home run, 33 ready for the next pitch, 31 a new one
X86_EXTERN_FUNC(__imp__sub_001D0830);
X86_FUNC(sub_001D0830) {
    uint32_t e = R32(ctx.esp + 4);
    if (duel.game) {
        if (e != 0x10) LOGR("ev %02X", e);
        if (e == 0x67 || e == 0x65 || e == 0x04 || e == 0x3F || e == 0x45) {
            uint32_t b = This(ctx, duel.game, 0xB9BE0, {}), o = R32(ctx.esp + 8);
            if (b) LOGR("   duel ball %.1f %.1f %.1f  dist %u object %08X", kernel::G<float>(b + 0x60) / 12, kernel::G<float>(b + 0x64) / 12, kernel::G<float>(b + 0x68) / 12, R32(b + 0x4A4), o);
        }
        if (e == 0x31) duel.hit_at = duel.land_at = duel.bounced = duel.contact = 0;
        else if (e == 0x04) duel.contact = duel.frame;
        else if (e == 0x47 && !duel.hit_at) {
            duel.hit_at = duel.contact ? duel.contact : duel.frame, duel.land_at = duel.bounced ? duel.frame : 0, duel.fell = nullptr, duel.deep = false;
        } else if (e == 0x45 || e == 0x7D) duel.hit_at = duel.land_at = 0;
        else if (e == 0x3F) duel.bounced = 1, Landed(ctx);
        else if (e == 0x33) LOGR("ready %d", duel.hit_at != 0), Resolve(ctx);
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
    uint32_t player = R32(ctx.esp + 4), hud = duel.game ? Screen(ctx, "INGAMEBPD") : 0;
    LOGR("start %u %08X", player, hud);
    if (!hud || duel.over) return __imp__sub_001EFDA0(ctx, base);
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
    const char* mode = SetupType() == kDuel ? "Batter/Pitcher Duel" : "Pitcher Showdown";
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
        LOGR("pause row %u", row);
        if (row == 2) {
            Virtual(ctx, menu, 0x13C, {1});
            kernel::W32(R32(0x65A690) + 0x18, 2);
            Event(ctx, "REMATCH");
            duel.game = 0;
            restarting = true;
            return kernel::Return(ctx, 0, 0);
        }
    }
    __imp__sub_00218AA0(ctx, base);
}
