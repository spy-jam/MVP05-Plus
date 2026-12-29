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
#include <random>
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
    std::string name;  // its file, as music.txt has it
    fs::path file;
    std::u16string artist, title, album;
    bool on = true;
    bool played = false;  // this time around
};
std::vector<Song> g_songs;
int g_now = -1;      // the song handed over last
int g_playing = -1;  // the game's place it was handed to (0-8)
Clock::time_point g_when{};
std::mt19937 g_random{std::random_device{}()};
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

// A song's names kept to what EA's own fit: the game copies them into its own fixed-size text (the Jukebox and
// "now playing"), sized for EA's soundtrack, and a longer name ran past it and crashed the game going back to the
// menus (a 60-character title overwrote a saved frame pointer with its text). EA's longest name is 30 characters
// (Louis XIV's "Finding Out True Love Is Blind") and its longest artist, title and album together 67 (Rock 'N' Roll
// Soldiers), so a name is cut to 30 and the three to 67, the album first, then the title.
constexpr size_t kNameMost = 30, kSongMost = 67;

std::u16string Cut(const std::u16string& s, size_t most) {
    if (s.size() <= most) return s;
    std::u16string t = s.substr(0, most);
    while (!t.empty() && t.back() == u' ') t.pop_back();
    return t;
}

Song Fit(Song s) {
    s.artist = Cut(s.artist, kNameMost), s.title = Cut(s.title, kNameMost), s.album = Cut(s.album, kNameMost);
    size_t over = s.artist.size() + s.title.size() + s.album.size();
    if (over > kSongMost) s.album = Cut(s.album, s.album.size() - std::min(s.album.size(), over - kSongMost));
    over = s.artist.size() + s.title.size() + s.album.size();
    if (over > kSongMost) s.title = Cut(s.title, s.title.size() - std::min(s.title.size(), over - kSongMost));
    return s;
}

void Name(int slot, const Song& song) {
    uint32_t locl = FindText();
    if (!locl) return;
    const Song s = Fit(song);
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

// the next song: any that's on and hasn't played this time around (not the last one again when there's another)
int Choose() {
    for (int pass = 0; pass < 2; pass++) {
        std::vector<int> c;
        int on = 0;
        for (const Song& s : g_songs) on += s.on;
        for (int i = 0; i < int(g_songs.size()); i++)
            if (g_songs[i].on && !g_songs[i].played && (i != g_now || on == 1)) c.push_back(i);
        if (!c.empty()) return c[std::uniform_int_distribution<size_t>(0, c.size() - 1)(g_random)];
        for (Song& s : g_songs) s.played = false;
    }
    return -1;
}

void WriteOff() {
    std::ofstream f(app::ExeDir() / "music" / "off.txt", std::ios::binary | std::ios::trunc);
    f << "# songs turned off on the Jukebox\n";
    for (const Song& s : g_songs)
        if (!s.on) f << s.name << "\n";
}

void ReadOff() {
    std::ifstream f(app::ExeDir() / "music" / "off.txt");
    std::string line;
    while (std::getline(f, line)) {
        line = Trim(line);
        for (Song& s : g_songs)
            if (s.name == line) s.on = false;
    }
}

std::string Redirect(const std::vector<std::string>& parts) {
    size_t n = parts.size();
    if (!g_text.empty() && n && Lower(parts[n - 1]) == "feeng.loc") return g_text.string();
    int k = SlotOf(parts);
    if (k < 0) return {};
    std::lock_guard<std::mutex> lock(g_lock);
    auto t = Clock::now();
    if (g_now >= 0 && g_playing == k && g_songs[g_now].on &&  // (the same song, still starting)
        std::chrono::duration<double>(t - g_when).count() < kSameSong) {
        g_when = t;
        return g_songs[g_now].file.string();
    }
    int next = Choose();
    if (next < 0) return {};
    g_now = next, g_playing = k, g_when = t;
    Song& s = g_songs[next];
    s.played = true;
    LOGR("music: menu%d.asf -> %s", k + 1, s.file.filename().string().c_str());
    Name(k, s);
    return s.file.string();
}
}  // namespace

bool InUse() { return !g_songs.empty(); }
int Count() { return int(g_songs.size()); }
std::u16string Row(int row) {
    constexpr size_t kLongest = 42, kBoth = 38, kArtist = 16;  // what fits beside On and Off: EA's longest, and any
    Song s = g_songs[row];
    if (s.artist.size() + s.title.size() > kLongest) {
        s.artist = Cut(s.artist, std::max(kBoth - std::min(kBoth, s.title.size()), kArtist));
        s.title = Cut(s.title, kBoth - std::min(kBoth, s.artist.size()));
    }
    return (s.artist.empty() ? u"" : s.artist + u" - ") + u"\"" + s.title + u"\"";
}
std::u16string Album(int row) { return Cut(g_songs[row].album, 40); }
bool On(int row) { return row >= 0 && row < Count() && g_songs[row].on; }
bool AnyOn() {
    return std::any_of(g_songs.begin(), g_songs.end(), [](const Song& s) { return s.on; });
}
bool Playing(int row) { return row == g_now; }
void Set(int row, bool on) {
    std::lock_guard<std::mutex> lock(g_lock);
    if (row < 0 || row >= Count() || g_songs[row].on == on) return;
    g_songs[row].on = on;
    WriteOff();
}
std::vector<bool> All() {
    std::vector<bool> on;
    for (const Song& s : g_songs) on.push_back(s.on);
    return on;
}
void SetAll(const std::vector<bool>& on) {
    std::lock_guard<std::mutex> lock(g_lock);
    for (size_t i = 0; i < on.size() && i < g_songs.size(); i++) g_songs[i].on = on[i];
    WriteOff();
}

void Load() {
    const fs::path dir = app::ExeDir() / "music";
    std::ifstream f(dir / "music.txt");
    if (!f) return;
    std::string line;
    while (Count() < kMost && std::getline(f, line)) {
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
        fs::path file = fs::path(std::u8string(cols[1].begin(), cols[1].end()));
        if (file.is_relative()) file = dir / file;
        std::error_code ec;
        if (!fs::is_regular_file(file, ec)) {
            LOGR("music: no %s", file.string().c_str());
            continue;
        }
        cols.resize(5);
        Song song{cols[1], file, U16(cols[2]), U16(cols[3]), U16(cols[4])};
        if (song.title.empty()) song.title = u"Untitled";
        g_songs.push_back(std::move(song));
    }
    if (g_songs.empty()) return;
    ReadOff();
    LOGR("music: %d song(s) in EA SPORTS TRAX", Count());
    std::error_code ec;
    if (fs::is_regular_file(dir / "feeng.loc", ec)) g_text = dir / "feeng.loc";
    kernel::SetDiscRedirect(Redirect);
}

}  // namespace music
