// A uniform, number font, head or face no archive has: a mod's models.big or ghead.big without one the game asks for. EA's
// loaders wait for ever on it, or go on with nothing and crash (a number font, 0x2E2D90). Two things here:
//  1. Behind a mod's archive the disc's own is opened too (0x11AEE0 opens the two), so whatever the mod leaves out is EA's.
//  2. A file neither has is swapped for the nearest of its kind (nearfiles), said once in the log.
// Every file by name goes through five functions, cdecl with the name first: is it there (0x128FE0), its size (0x129080),
// and three loaders (0x128DF0, 0x129120, 0x1291D0). EA's own second choice for a uniform's or font's missing letter is its
// number's "a", so the font and uniform loaders (0x1299D0, 0x129B10) only hear "yes" about another club's when there's no
// "a" either.
#include <cctype>
#include <cstring>
#include <mutex>
#include <set>

#include "../common/bigfile.h"
#include "../common/mods.h"
#include "../common/near_files.h"
#include "core/log.h"
#include "xdk/hle.h"

namespace {

constexpr const char* kArchives[] = {"models.big", "ghead.big"};

bool FromMod(const char* archive) {
    if (mods::Enabled().empty()) return false;
    const std::string found = bigfile::FindAsset({"data", archive}).string();
    for (auto& m : mods::Enabled())
        if (found.compare(0, m.string().size(), m.string()) == 0) return true;
    return false;
}

const std::set<std::string>& Known() {
    static std::set<std::string> known;
    static std::once_flag once;
    std::call_once(once, [] {
        std::vector<uint8_t> start;
        for (const char* a : kArchives)
            for (const char* own : {"", "~"})
                if (kernel::ReadGameFile(std::string("D:\\data\\") + own + a, start, 1 << 20))
                    for (auto& n : nearfiles::Names(start)) known.insert(n);
        LOGR("missing files: %zu names known", known.size());
    });
    return known;
}

std::string Name(uint32_t at) {
    if (!at) return {};
    const char* s = reinterpret_cast<const char*>(kernel::HostPtr(at));
    const size_t n = strnlen(s, 32);
    return n >= 8 && n < 16 ? std::string(s, n) : std::string();
}

thread_local bool g_asking = false;  // (one of these from inside another: as it is)

bool There(X86Context& ctx, uint32_t name) {
    const bool was = g_asking;
    g_asking = true;
    const bool there = kernel::CallGuest(ctx, 0x128FE0, {name, 0}) & 0xFF;
    g_asking = was;
    return there;
}

// (only_asked: whether it's there, not loading it)
// the file to load in place of name, "" when it's the right one or there's nothing like it
std::string Instead(X86Context& ctx, uint32_t at, bool only_asked = false) {
    if (g_asking) return {};
    std::string name = Name(at);
    if (name.empty() || name.find_first_of("/\\:") != std::string::npos) return {};
    for (char& c : name) c = char(std::tolower(uint8_t(c)));
    std::string give = nearfiles::Instead(Known(), name);
    if (give == name || (!Known().count(name) && There(ctx, at))) return {};
    if (give.empty() && name.find(".xsh") == std::string::npos && name.find(".or") == std::string::npos) return {};
    if (give.empty() && only_asked) return {};
    static std::mutex lock;
    static std::set<std::string> said;
    std::lock_guard<std::mutex> l(lock);
    if (said.insert(name).second)
        LOGR("missing files: %s isn't in the game or the mods%s%s", name.c_str(), give.empty() ? "" : ", in its place ", give.c_str());
    return give;
}

// fn(name, ...) with another name: the same arguments on a new stretch of the guest's stack, the name after them
template <class F>
void With(X86Context& ctx, uint8_t* base, const std::string& name, F fn) {
    const uint32_t esp = ctx.esp;
    uint32_t a[4];
    for (int i = 0; i < 4; i++) a[i] = kernel::R32(esp + 4 * i);
    ctx.esp = (esp - 64) & ~3u;
    const uint32_t text = ctx.esp + 32;
    std::memcpy(kernel::HostPtr(text), name.c_str(), name.size() + 1);
    a[1] = text;
    for (int i = 0; i < 4; i++) kernel::W32(ctx.esp + 4 * i, a[i]);
    fn(ctx, base);
    ctx.esp = esp + 4;
}

}  // namespace

#define LOADER(addr)                                                             \
    X86_EXTERN_FUNC(__imp__sub_##addr);                                          \
    X86_FUNC(sub_##addr) {                                                       \
        const std::string give = Instead(ctx, kernel::R32(ctx.esp + 4));         \
        if (give.empty()) return __imp__sub_##addr(ctx, base);                   \
        With(ctx, base, give, __imp__sub_##addr);                                \
    }
LOADER(00129080)
LOADER(00128DF0)
LOADER(00129120)
LOADER(001291D0)

X86_EXTERN_FUNC(__imp__sub_00128FE0);
X86_FUNC(sub_00128FE0) {
    const uint32_t ret = kernel::R32(ctx.esp), name = kernel::R32(ctx.esp + 4);
    __imp__sub_00128FE0(ctx, base);
    if ((ctx.eax & 0xFF) || g_asking) return;
    if (ret != 0x129A25 && ret != 0x129A4D && ret != 0x129B33 && ret != 0x129B5E) return;
    std::string n = Name(name);
    if (n.size() < 6) return;
    if (n[4] != 'a') {  // (EA asks for the "a" next: only when that's not there either is it another club's)
        std::string a = n;
        a[4] = 'a';
        if (Known().count(a)) return;
    }
    const uint32_t eax = ctx.eax;
    if (!Instead(ctx, name, true).empty()) ctx.eax = eax | 1;
    else ctx.eax = eax;
}

// The two archives opened for the whole session. A name is looked for in the one opened first, first: the disc's own
// goes behind (checked with a file whose size differs in the two).
X86_EXTERN_FUNC(__imp__sub_0011AEE0);
X86_FUNC(sub_0011AEE0) {
    __imp__sub_0011AEE0(ctx, base);
    static bool done = false;
    if (done) return;
    done = true;
    const uint32_t eax = ctx.eax;
    for (const char* a : kArchives) {
        if (!FromMod(a)) continue;
        const uint32_t esp = ctx.esp;
        ctx.esp -= 64;
        const uint32_t text = ctx.esp + 16;
        std::string own = std::string("~") + a;
        std::memcpy(kernel::HostPtr(text), own.c_str(), own.size() + 1);
        const uint32_t ok = kernel::CallGuest(ctx, 0x2DC784, {text, 0, 0, ctx.esp + 4}) & 0xFF;
        LOGR("missing files: the disc's own %s behind the mod's: %s", a, ok ? "open" : "couldn't be opened");
        ctx.esp = esp;
    }
    ctx.eax = eax;
}
