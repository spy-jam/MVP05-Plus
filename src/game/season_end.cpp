// The regular season's last day, kept for League News. The day after the last scheduled games the dynasty moves to its next
// phase (0x1CCD90): it picks the awards, sets up the playoffs, moves the season's tables away and empties them, the clubs'
// records with them. A save from the day before is what League News needs for the final standings, the awards and every
// game, and nobody thinks of making one. So just before it the dynasty is written the way the game saves it (0x1C9410,
// thiscall on the database: buffer, size, the parts, parts to skip, a writer), into memory of its own, and kept beside the
// backups (saves::KeepSeason). Your own save isn't touched. Which save it is: the one with the bytes the dynasty was last
// saved as, or loaded from.
#include "season_end.h"

#include <cstring>

#include "../common/save_backup.h"
#include "core/log.h"
#include "kernel/kernel.h"
#include "kernel/memory.h"
#include "xdk/hle.h"

namespace {
constexpr uint32_t kDatabase = 0x657288, kWriter = 0x59AF98;
struct Last {
    uint32_t size = 0, parts = 0, skip = 0;
    uint8_t signature[20] = {};
} g_last;
bool g_writing = false;
}  // namespace

void seasonend::Saved(uint32_t buffer, uint32_t size, uint32_t parts, uint32_t skip) {
    // (a dynasty's or owner mode's: over 2 MB. The Options, profiles and rosters are smaller)
    if (g_writing || !buffer || size < 0x200000) return;
    g_last.size = size;
    g_last.parts = parts;
    g_last.skip = skip;
    saves::Sign(static_cast<const uint8_t*>(kernel::HostPtr(buffer)), size, g_last.signature);
}

X86_EXTERN_FUNC(__imp__sub_001CCD90);
X86_FUNC(sub_001CCD90) {
    const uint32_t self = ctx.ecx, esp = ctx.esp, eax = ctx.eax, edx = ctx.edx;
    if (const uint32_t db = kernel::R32(kDatabase); db && g_last.size) {
        uint32_t at = 0, size = g_last.size;
        if (mem::AllocateVirtual(at, size, 0x3000, 4) == 0 && at) {
            std::memset(kernel::HostPtr(at), 0, g_last.size);
            ctx.esp -= 64;
            const uint32_t writer = ctx.esp + 32;
            kernel::W32(writer, kWriter);
            kernel::W32(writer + 4, 0);
            g_writing = true;
            ctx.ecx = db;
            kernel::CallGuest(ctx, 0x1C9410, {at, g_last.size, g_last.parts, g_last.skip, writer});
            g_writing = false;
            if (!saves::KeepSeason(static_cast<const uint8_t*>(kernel::HostPtr(at)), g_last.size, g_last.signature))
                LOGR("season's last day: not kept (this dynasty has no save yet, or backups are off)");
            uint32_t all = 0;
            mem::FreeVirtual(at, all, 0x8000);
        } else {
            LOGR("season's last day: no memory to copy the dynasty");
        }
        ctx.ecx = self, ctx.esp = esp, ctx.eax = eax, ctx.edx = edx;
    }
    __imp__sub_001CCD90(ctx, base);
}
