// MVP 06's deliveries, 59 to 85 (the mod "MVP 06 Deliveries", tools/installer/windups06.py).
//  - With the mod off, or another mod's animations or datafile.big in front of it, a pitcher who has one gets the nearest
//    of MVP 05's own: the game asks for his bank, SIGP0074 say, and stops as he starts to throw. His save keeps his number.
//  - Edit Player's list (0x5C7868) has EA's 59 only: a player with another opens on its first, and saving anything else
//    about him would have given him that one.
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
constexpr uint32_t kOwn = 59, kDelivery = 0x1A;
// (the draft class's too: tools/saves/draft05.py, _DELIVERY)
constexpr uint8_t kNearest[] = {5, 6, 7, 0, 1, 2, 8, 5, 6, 7, 0, 1, 2, 8, 8, 8, 9, 5, 6, 7, 0, 1, 2, 8, 8, 9, 4};

// how many deliveries the game has: 59, or more with the mod's two files both in use
uint32_t Count() {
    static const uint32_t count = [] {
        const auto anims = bigfile::FindAsset({"data", "anims", "anims.big"});
        const auto times = bigfile::FindAsset({"data", "datafile", "datafile.big"});
        if (anims.empty() || anims.parent_path().parent_path() != times.parent_path().parent_path()) return kOwn;
        std::vector<uint8_t> start;
        if (!kernel::ReadGameFile("D:\\data\\anims\\anims.big", start, 1 << 20)) return kOwn;
        uint32_t most = kOwn;
        for (auto& n : nearfiles::Names(start))
            if (n.size() == 12 && n.compare(0, 4, "sigp") == 0 && n.compare(8, 4, ".ord") == 0)
                most = std::max(most, uint32_t(std::atoi(n.c_str() + 4)) + 1);
        if (most > kOwn) LOGR("deliveries: %u, MVP 06's with them", most);
        return most;
    }();
    return count;
}
}  // namespace

// a pitcher's number of this kind, for a game (thiscall: which, player)
X86_EXTERN_FUNC(__imp__sub_0019F840);
X86_FUNC(sub_0019F840) {
    const bool delivery = kernel::R32(ctx.esp + 4) == kDelivery;
    __imp__sub_0019F840(ctx, base);
    if (!delivery || ctx.eax < kOwn || ctx.eax < Count()) return;
    const uint32_t k = ctx.eax - kOwn;
    ctx.eax = k < sizeof kNearest ? kNearest[k] : 0;
}

// a player's number of this kind, written (thiscall on the database: which, player, value)
X86_EXTERN_FUNC(__imp__sub_001ACB10);
X86_FUNC(sub_001ACB10) {
    if (kernel::R32(ctx.esp) == 0x528A73 && kernel::R32(ctx.esp + 4) == kDelivery) {
        const uint32_t player = kernel::R32(ctx.esp + 8), place = kernel::R32(ctx.esi + 0x420);
        const uint32_t db = ctx.ecx, edx = ctx.edx;
        const uint32_t now = kernel::CallGuest(ctx, 0x1AC890, {kDelivery, player});
        ctx.ecx = db, ctx.edx = edx;
        if (now >= kOwn && now < 128 && (place == 0 || place >= kOwn)) kernel::W32(ctx.esp + 12, now);
    }
    __imp__sub_001ACB10(ctx, base);
}
