// See music.h.
#include "music.h"

#include <cctype>
#include <chrono>
#include <cstdlib>
#include <algorithm>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <string>
#include <vector>

#include "app/app.h"
#include "core/log.h"
#include "kernel/kernel.h"
#include "kernel/memory.h"

namespace music {
namespace {
namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;

constexpr int kSlots = 9;
constexpr int kTraxTitle = 3133;  // feeng.loc: "EA SPORTS™ TRAX"; then each slot's artist, title and album
constexpr double kSameSong = 4.0;  // seconds: a slot's file opened again this soon is the same song still starting

struct Song {
    fs::path file;
    std::u16string artist, title, album;
    int slot = -1;  // its own slot (0-8), or -1: the shared pool
    int plays = 0;
};
std::vector<Song> g_songs;
struct Slot {
    int next = -1;  // the song its Jukebox row names: the one it plays when it next comes up
    int now = -1;   // the song handed over last
    Clock::time_point when{};
};
Slot g_slots[kSlots];
int g_playing = -1;  // the slot whose song is playing
bool g_named = false;  // every row named once (at the first song)
std::mutex g_lock;
uint32_t g_locl = 0;  // the game's feeng.loc text in memory: its LOCL chunk
fs::path g_text;      // the Music tab's copy of feeng.loc (room after each song's names), served for the game's

std::string Trim(std::string s) {
    while (!s.empty() && (s.back() == '\r' || s.back() == ' ' || s.back() == '\t')) s.pop_back();
    size_t a = s.find_first_not_of(" \t");
    return a == std::string::npos ? std::string() : s.substr(a);
}

std::u16string U16(const std::string& s) {  // UTF-8 -> UTF-16 (the Basic Multilingual Plane; others as '?')
    std::u16string out;
    for (size_t i = 0; i < s.size();) {
        unsigned char c = s[i];
        uint32_t cp = '?';
        int n = 1;
        if (c < 0x80) cp = c;
        else if ((c >> 5) == 6 && i + 1 < s.size()) cp = (c & 0x1F) << 6 | (s[i + 1] & 0x3F), n = 2;
        else if ((c >> 4) == 14 && i + 2 < s.size()) cp = (c & 0x0F) << 12 | (s[i + 1] & 0x3F) << 6 | (s[i + 2] & 0x3F), n = 3;
        else if ((c >> 3) == 30) n = 4;
        out.push_back(cp < 0x10000 ? char16_t(cp) : u'?');
        i += n;
    }
    return out;
}

std::string Lower(std::string s) {
    for (char& c : s) c = char(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

std::vector<std::pair<uint32_t, uint32_t>> Regions() {
    std::vector<std::pair<uint32_t, uint32_t>> out;
    constexpr uint32_t kCommit = 0x1000;
    for (uint32_t a = mem::kUserLow; a < mem::kUserHigh;) {
        mem::RegionInfo r{};
        if (!mem::QueryVirtual(a, r) || !r.size) break;
        if (r.state == kCommit) out.push_back({r.base, r.size});
        if (r.base + r.size <= a) break;
        a = r.base + r.size;
    }
    out.push_back({mem::kContiguousBase, mem::kPhysicalSize});
    return out;
}

bool Inside(uint32_t va, uint32_t n) {
    for (auto [base, size] : Regions())
        if (va >= base && uint64_t(va) + n <= uint64_t(base) + size) return true;
    return false;
}

uint32_t U32(uint32_t va) {
    uint32_t v;
    std::memcpy(&v, kernel::HostPtr(va), 4);
    return v;
}

// a LOCL chunk whose string kTraxTitle starts "EA SPORTS"
bool IsTrax(uint32_t locl) {
    if (!Inside(locl, 16) || std::memcmp(kernel::HostPtr(locl), "LOCL", 4) != 0) return false;
    uint32_t n = U32(locl + 12);
    if (n <= uint32_t(kTraxTitle + 3 * kSlots) || n > 100000 || !Inside(locl + 16, 4 * n)) return false;
    uint32_t at = locl + U32(locl + 16 + 4 * kTraxTitle);
    static const char16_t kEa[] = u"EA SPORTS";
    return Inside(at, sizeof kEa - 2) && std::memcmp(kernel::HostPtr(at), kEa, sizeof kEa - 2) == 0;
}

uint32_t FindText() {
    if (g_locl && IsTrax(g_locl)) return g_locl;
    g_locl = 0;
    for (auto [base, size] : Regions()) {
        const uint8_t* p = static_cast<const uint8_t*>(kernel::HostPtr(base));
        for (uint32_t o = 0; o + 16 <= size; o++)
            if (p[o] == 'L' && p[o + 1] == 'O' && p[o + 2] == 'C' && p[o + 3] == 'L' && IsTrax(base + o)) {
                g_locl = base + o;
                LOGR("music: the game's text is at %08X", g_locl);
                return g_locl;
            }
    }
    LOGR("music: the game's text isn't in memory yet");
    return 0;
}

// string i of the text, rewritten in its own space (the Music tab's feeng.loc leaves room after each song name)
void Put(uint32_t locl, int i, const std::u16string& s) {
    uint32_t at = locl + U32(locl + 16 + 4 * i), end = locl + U32(locl + 16 + 4 * (i + 1));
    if (end <= at) return;
    size_t room = (end - at) / 2 - 1;  // characters, leaving a 0 after
    std::u16string t = s.substr(0, room);
    t.resize(room + 1, u'\0');
    std::memcpy(kernel::HostPtr(at), t.data(), t.size() * 2);
    if (s.size() > room) LOGR("music: \"%s...\" cut to %zu characters", std::string(s.begin(), s.end()).c_str(), room);
}

void Name(int slot, const Song& s) {
    uint32_t locl = FindText();
    if (!locl) return;
    int i = kTraxTitle + 1 + 3 * slot;
    Put(locl, i, s.artist);
    Put(locl, i + 1, s.title);
    Put(locl, i + 2, s.album);
}

// audio\music\menuN.asf -> N - 1, else -1
int SlotOf(const std::vector<std::string>& parts) {
    size_t n = parts.size();
    if (n < 3 || Lower(parts[n - 3]) != "audio" || Lower(parts[n - 2]) != "music") return -1;
    std::string f = Lower(parts[n - 1]);
    if (f.size() != 9 || f.compare(0, 4, "menu") != 0 || f.compare(5, 4, ".asf") != 0) return -1;
    int k = f[4] - '1';
    return k >= 0 && k < kSlots ? k : -1;
}

// the songs a slot plays: its own, and the shared pool; a slot with neither plays from all of them
std::vector<int> Choices(int k) {
    std::vector<int> mine, all;
    for (int i = 0; i < int(g_songs.size()); i++) {
        all.push_back(i);
        if (g_songs[i].slot == k || g_songs[i].slot < 0) mine.push_back(i);
    }
    return mine.empty() ? all : mine;
}

// the slot's next song: the one played least (then the one longest waiting, in list order after its last), not one
// another row names when there's a choice
int Choose(int k) {
    std::vector<int> c = Choices(k);
    if (c.empty()) return -1;
    auto named = [&](int i) {
        for (int j = 0; j < kSlots; j++)
            if (j != k && (g_slots[j].next == i || (j == g_playing && g_slots[j].now == i))) return true;
        return false;
    };
    int best = -1;
    int start = g_slots[k].now + 1;
    for (int pass = 0; pass < 2 && best < 0; pass++)
        for (size_t n = 0; n < c.size(); n++) {
            int i = c[(n + size_t(std::max(0, start))) % c.size()];
            if (pass == 0 && named(i) && c.size() > 1) continue;
            if (best < 0 || g_songs[i].plays < g_songs[best].plays) best = i;
        }
    return best;
}

void NameRow(int k, int i) {
    if (i >= 0) Name(k, g_songs[i]);
}

std::string Redirect(const std::vector<std::string>& parts) {
    size_t n = parts.size();
    if (!g_text.empty() && n && Lower(parts[n - 1]) == "feeng.loc") return g_text.string();
    int k = SlotOf(parts);
    if (k < 0) return {};
    std::lock_guard<std::mutex> lock(g_lock);
    Slot& slot = g_slots[k];
    auto t = Clock::now();
    double since = std::chrono::duration<double>(t - slot.when).count();
    if (slot.now >= 0 && since < kSameSong && g_playing == k) {  // (the same song, still starting)
        slot.when = t;
        return g_songs[slot.now].file.string();
    }
    if (slot.next < 0) slot.next = Choose(k);
    if (slot.next < 0) return {};
    int prev = g_playing;
    slot.now = slot.next;
    slot.when = t;
    g_playing = k;
    Song& s = g_songs[slot.now];
    s.plays++;
    LOGR("music: menu%d.asf -> %s (played %d)", k + 1, s.file.filename().string().c_str(), s.plays);
    NameRow(k, slot.now);  // its row: the song playing now
    slot.next = Choose(k);
    if (!g_named && FindText()) {  // the first song with the text loaded: every other row names its first
        g_named = true;
        for (int j = 0; j < kSlots; j++)
            if (j != k) {
                if (g_slots[j].next < 0) g_slots[j].next = Choose(j);
                NameRow(j, g_slots[j].next);
            }
    } else if (prev >= 0 && prev != k) {  // the slot played before is done: its row names its next song
        g_slots[prev].next = Choose(prev);
        NameRow(prev, g_slots[prev].next);
    }
    return s.file.string();
}
}  // namespace

void Load() {
    const fs::path dir = app::ExeDir() / "music";
    std::ifstream f(dir / "music.txt");
    if (!f) return;
    std::string line;
    int count = 0;
    while (std::getline(f, line)) {
        line = Trim(line);
        if (line.empty() || line[0] == '#') continue;
        std::vector<std::string> cols;
        size_t s = 0;
        while (true) {
            size_t e = line.find('|', s);
            cols.push_back(Trim(line.substr(s, e == std::string::npos ? std::string::npos : e - s)));
            if (e == std::string::npos) break;
            s = e + 1;
        }
        if (cols.size() < 2) continue;
        int k = cols[0] == "*" ? -1 : std::atoi(cols[0].c_str()) - 1;
        if (k < -1 || k >= kSlots) continue;
        fs::path file = fs::path(std::u8string(cols[1].begin(), cols[1].end()));
        if (file.is_relative()) file = dir / file;
        std::error_code ec;
        if (!fs::is_regular_file(file, ec)) {
            LOGR("music: no %s", file.string().c_str());
            continue;
        }
        Song song{file, U16(cols.size() > 2 ? cols[2] : ""), U16(cols.size() > 3 ? cols[3] : ""),
                  U16(cols.size() > 4 ? cols[4] : ""), k};
        g_songs.push_back(std::move(song));
        count++;
    }
    if (!count) return;
    int pool = 0;
    for (const Song& g : g_songs) pool += g.slot < 0;
    LOGR("music: %d song(s), %d shared", count, pool);
    std::error_code ec;
    if (fs::is_regular_file(dir / "feeng.loc", ec)) g_text = dir / "feeng.loc";
    kernel::SetDiscRedirect(Redirect);
}

}  // namespace music
