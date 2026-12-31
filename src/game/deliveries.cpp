// MVP 06's deliveries, 59 to 85, and batting stances, 66 to 101 (the mod "MVP 06 Content", tools/installer/windups06.py).
//  - With the mod off, or another mod's animations or datafile.big in front of it, a pitcher who has one gets the nearest
//    of MVP 05's own: the game asks for his bank, SIGP0074 say, and stops as he starts to throw. His save keeps his number.
//    A batter's stance is the same (his bank SIGB0070; asked through sub_001A16A0, in hooks.cpp).
//  - Edit Player's lists (0x5C7868, stances 0x5C7760) have EA's 59 and 66 only: a player with another opens on its first,
//    and saving anything else about him would have given him that one.
#include <algorithm>
#include <string>
#include <vector>

#include "../common/bigfile.h"
#include "../common/near_files.h"
#include "core/log.h"
#include "kernel/kernel.h"
#include "kernel/memory.h"
#include "xdk/hle.h"

namespace {
constexpr uint32_t kOwn = 59, kDelivery = 0x1A, kOwnStances = 66, kStance = 0x21;
// (the draft class's too: tools/saves/draft05.py, _DELIVERY)
constexpr uint8_t kNearest[] = {5, 6, 7, 0, 1, 2, 8, 5, 6, 7, 0, 1, 2, 8, 8, 8, 9, 5, 6, 7, 0, 1, 2, 8, 8, 9, 4};

// (06's are normal, open and closed, in fours of threes: generic, back, upright, wide; draft05.py's _STANCE)
constexpr uint8_t kNearestStance[] = {0, 4, 6, 0, 4, 6, 0, 4, 6, 1, 1, 1, 1, 1, 1, 1, 1, 1,
                                      3, 3, 3, 3, 3, 3, 3, 3, 3, 2, 2, 2, 2, 2, 2, 2, 2, 2};
bool g_raw = false;  // his number as it's kept

struct Counts {
    uint32_t deliveries = kOwn, stances = kOwnStances;
};
// how many the game has: 59 and 66, or more with the mod's two files both in use
const Counts& Count() {
    static const Counts count = [] {
        Counts c;
        const auto anims = bigfile::FindAsset({"data", "anims", "anims.big"});
        const auto times = bigfile::FindAsset({"data", "datafile", "datafile.big"});
        if (anims.empty() || anims.parent_path().parent_path() != times.parent_path().parent_path()) return c;
        std::vector<uint8_t> start;
        if (!kernel::ReadGameFile("D:\\data\\anims\\anims.big", start, 1 << 20)) return c;
        for (auto& n : nearfiles::Names(start)) {
            if (n.size() != 12 || n.compare(8, 4, ".ord") != 0) continue;
            const uint32_t many = uint32_t(std::atoi(n.c_str() + 4)) + 1;
            if (n.compare(0, 4, "sigp") == 0) c.deliveries = std::max(c.deliveries, many);
            if (n.compare(0, 4, "sigb") == 0) c.stances = std::max(c.stances, many);
        }
        if (c.deliveries > kOwn) LOGR("MVP 06's with them: %u deliveries, %u stances", c.deliveries, c.stances);
        return c;
    }();
    return count;
}

// a player's number as it's kept, for one the edit screen can't show (0 when it can)
uint32_t Kept(X86Context& ctx, uint32_t get, uint32_t which, uint32_t own, uint32_t place) {
    const uint32_t db = ctx.ecx, edx = ctx.edx;
    g_raw = true;
    const uint32_t now = kernel::CallGuest(ctx, get, {which, kernel::R32(ctx.esp + 8)});
    g_raw = false;
    ctx.ecx = db, ctx.edx = edx;
    return now >= own && now < 128 && (place == 0 || place >= own) ? now : 0;
}
}  // namespace

// whether the game has them now, for the rookies who come with one (hooks.cpp)
bool Has06Deliveries() { return Count().deliveries >= kOwn + sizeof kNearest; }
bool Has06Stances() { return Count().stances >= kOwnStances + sizeof kNearestStance; }

// a batter's stance, for a game (hooks.cpp, sub_001A16A0)
uint32_t StanceHere(uint32_t field, uint32_t stance) {
    if (field != kStance || g_raw || stance < kOwnStances || stance < Count().stances) return stance;
    const uint32_t k = stance - kOwnStances;
    return k < sizeof kNearestStance ? kNearestStance[k] : 0;
}

// a pitcher's number of this kind, for a game (thiscall: which, player)
X86_EXTERN_FUNC(__imp__sub_0019F840);
X86_FUNC(sub_0019F840) {
    const bool delivery = kernel::R32(ctx.esp + 4) == kDelivery;
    __imp__sub_0019F840(ctx, base);
    if (!delivery || g_raw || ctx.eax < kOwn || ctx.eax < Count().deliveries) return;
    const uint32_t k = ctx.eax - kOwn;
    ctx.eax = k < sizeof kNearest ? kNearest[k] : 0;
}

// a pitcher's and a player's number of a kind, written (thiscall on the database: which, player, value)
X86_EXTERN_FUNC(__imp__sub_001ACB10);
X86_FUNC(sub_001ACB10) {
    if (kernel::R32(ctx.esp) == 0x528A73 && kernel::R32(ctx.esp + 4) == kDelivery)
        if (const uint32_t now = Kept(ctx, 0x1ACAB0, kDelivery, kOwn, kernel::R32(ctx.esi + 0x420))) kernel::W32(ctx.esp + 12, now);
    __imp__sub_001ACB10(ctx, base);
}
X86_EXTERN_FUNC(__imp__sub_001AC970);
X86_FUNC(sub_001AC970) {
    if (kernel::R32(ctx.esp) == 0x5287B5 && kernel::R32(ctx.esp + 4) == kStance)
        if (const uint32_t now = Kept(ctx, 0x1AC890, kStance, kOwnStances, kernel::R32(ctx.esi + 0x350))) kernel::W32(ctx.esp + 12, now);
    __imp__sub_001AC970(ctx, base);
}
