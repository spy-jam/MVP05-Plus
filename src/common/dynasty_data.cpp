// See dynasty_data.h.
#include "dynasty_data.h"

#include "kernel/kernel.h"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <functional>
#include <sstream>
#include <string>
#include <vector>

#include "app/app.h"
#include "bigfile.h"
#include "core/log.h"
#include "tools_overlay.h"

namespace dynastydata {
namespace {
namespace fs = std::filesystem;

std::string Lower(std::string s) {
    for (auto& c : s) c = char(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

std::string Num(double v) {
    char b[32];
    std::snprintf(b, sizeof b, "%.6g", v);
    return b;
}

// each data row (first field a number) given to edit as fields; the rest kept as it was
std::string EachRow(const std::string& text, const std::function<void(std::vector<std::string>&)>& edit) {
    std::string out;
    size_t pos = 0;
    while (pos < text.size()) {
        size_t end = text.find('\n', pos);
        bool nl = end != std::string::npos;
        std::string line = text.substr(pos, (nl ? end : text.size()) - pos);
        pos = nl ? end + 1 : text.size();
        bool cr = !line.empty() && line.back() == '\r';
        if (cr) line.pop_back();
        std::vector<std::string> f;
        size_t a = 0;
        while (true) {
            size_t b = line.find(',', a);
            f.push_back(line.substr(a, b == std::string::npos ? std::string::npos : b - a));
            if (b == std::string::npos) break;
            a = b + 1;
        }
        if (!f.empty() && !f[0].empty() && std::isdigit(static_cast<unsigned char>(f[0][0]))) {
            edit(f);
            line.clear();
            for (size_t i = 0; i < f.size(); i++) line += (i ? "," : "") + f[i];
        }
        out += line + (cr ? "\r" : "") + (nl ? "\n" : "");
    }
    return out;
}

double D(const std::string& s) { return std::atof(s.c_str()); }

// progbadj/progpadj: Age,Star,Up,Down,Same
std::string Development(const std::string& t, double up_x, double down_x) {
    return EachRow(t, [&](std::vector<std::string>& f) {
        if (f.size() < 5) return;
        double up = D(f[2]) * up_x, down = D(f[3]) * down_x;
        if (up + down > 1) {
            double k = 1 / (up + down);
            up *= k;
            down *= k;
        }
        f[2] = Num(up);
        f[3] = Num(down);
        f[4] = Num(std::max(0.0, 1 - up - down));
    });
}

// resign.csv: Age,Star Level,Chance of re-signing (percent)
std::string Resign(const std::string& t, int delta) {
    return EachRow(t, [&](std::vector<std::string>& f) {
        if (f.size() < 3) return;
        int c = std::atoi(f[2].c_str());
        if (c > 0) f[2] = std::to_string(std::clamp(c + delta, 1, 99));
    });
}

// retire.csv: Age,SL1..SL5 (percent a year); 45, where everyone retires, kept
std::string Retire(const std::string& t, double x) {
    return EachRow(t, [&](std::vector<std::string>& f) {
        if (std::atoi(f[0].c_str()) >= 45) return;
        for (size_t i = 1; i < f.size(); i++)
            if (!f[i].empty()) f[i] = std::to_string(std::clamp(int(std::atoi(f[i].c_str()) * x + 0.5), 0, 100));
    });
}

// star.csv: position,distro,1..5 (the share of rookies at each star level)
std::string Rookies(const std::string& t, int level) {
    // 1 better, 2 much better, 3 weaker, around 58/27/10/3.5/1.5: what the players they replace average over 22 winters,
    // which keeps the league's star levels as they are (the file's 52/24/12/8/4 would fill it with stars). The game
    // draws from this file only when hooks.cpp's sub_004842F0 asks it to.
    static const double kBetter[3][5] = {{0.51, 0.285, 0.13, 0.05, 0.025}, {0.44, 0.30, 0.155, 0.07, 0.035},
                                         {0.66, 0.24, 0.07, 0.02, 0.01}};
    std::string out;
    bool header = true;
    std::istringstream in(t);
    std::string line;
    while (std::getline(in, line)) {
        bool cr = !line.empty() && line.back() == '\r';
        if (cr) line.pop_back();
        if (!header && !line.empty()) {
            std::vector<std::string> f;
            std::stringstream ls(line);
            std::string x;
            while (std::getline(ls, x, ',')) f.push_back(x);
            if (f.size() >= 7) {
                for (int i = 0; i < 5; i++) f[2 + i] = Num(kBetter[level - 1][i]);
                line.clear();
                for (size_t i = 0; i < f.size(); i++) line += (i ? "," : "") + f[i];
            }
        }
        header = false;
        out += line + (cr ? "\r\n" : "\n");
    }
    return out;
}

// a BIG in data/database: each named entry given new text by its edit; written to tweaks if any changed
bool EditBig(const char* big_name, const std::vector<std::pair<std::string, std::function<std::string(const std::string&)>>>& edits,
             std::string& done) {
    fs::path src = bigfile::FindAsset({"data", "database", big_name});
    bigfile::Archive big;
    if (src.empty() || !bigfile::Read(src, big)) {
        LOGR("dynasty tweaks: no assets/data/database/%s", big_name);
        return false;
    }
    bool any = false;
    for (auto& en : big.entries)
        for (auto& [name, edit] : edits) {
            if (Lower(en.name) != name) continue;
            std::string text;
            if (!bigfile::Text(en, text)) continue;
            bigfile::SetText(en, edit(text));
            done += (done.empty() ? "" : ", ") + name;
            any = true;
        }
    if (any) bigfile::Write(bigfile::TweaksDir({"data", "database"}) / big_name, big);
    return any;
}
}  // namespace

void Apply() {
    std::error_code rm;
    for (const char* n : {"progress.big", "rookie.big", "resign.csv"})  // last time's, if any
        fs::remove(app::ExeDir() / "tweaks" / "data" / "database" / n, rm);
    const double up = tools::g_dev_speed / 100.0, down = tools::g_aging / 100.0,
                 retire = tools::g_retirement / 100.0;
    const int resign = int(tools::g_resign_chance) - 100;
    std::string done;
    bool any = false;
    {
        std::vector<std::pair<std::string, std::function<std::string(const std::string&)>>> edits;
        // dev_balance: the side it favors goes up more and down half as much less, the other the opposite
        const double tilt = (std::clamp<int>(int(tools::g_dev_balance), 70, 130) - 100) / 100.0;
        for (auto& [n, x] : {std::pair<const char*, double>{"progbadj.csv", -tilt}, {"progpadj.csv", tilt}}) {
            const double u = up * (1 + x), d = down * (1 - x / 2);
            if (u != 1 || d != 1) edits.push_back({n, [=](const std::string& t) { return Development(t, u, d); }});
        }
        if (!edits.empty()) any |= EditBig("progress.big", edits, done);
    }
    {
        std::vector<std::pair<std::string, std::function<std::string(const std::string&)>>> edits;
        if (retire != 1) edits.push_back({"retire.csv", [=](const std::string& t) { return Retire(t, retire); }});
        int q = int(tools::g_rookie_quality);
        if (q >= 1 && q <= 3) edits.push_back({"star.csv", [=](const std::string& t) { return Rookies(t, q); }});
        if (!edits.empty()) any |= EditBig("rookie.big", edits, done);
    }
    if (resign) {
        fs::path src = bigfile::FindAsset({"data", "database", "resign.csv"});
        if (!src.empty()) {
            std::ifstream f(src, std::ios::binary);
            std::string t((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
            std::ofstream(bigfile::TweaksDir({"data", "database"}) / "resign.csv", std::ios::binary) << Resign(t, resign);
            done += std::string(done.empty() ? "" : ", ") + "resign.csv";
            any = true;
        }
    }
    if (any) {
        bigfile::UseTweaks();
        LOGR("dynasty tweaks: %s (in tweaks)", done.c_str());
    }
}

// Playing time players expect (the role part of a player's happiness, default.xbe 0x45FBA0; FORMAT_NOTES "Player
// mood"): a hitter's role is earned by plate appearances a team game, over 4.2 / 3.5 / 2.65 / 1.35 for Indispensable
// / Everyday / Situational / Backup (floats at 0x5AF164, read only at 0x45FA94); a pitcher's by starts and games, in
// four tables of 9 bytes by each 20 team games (0x5AF174: starts for an Ace in the rotation, 0x5AF17D and 0x5AF186
// starts for a Starter and a Spot Starter out of it, 0x5AF18F games for Relief; read only at 0x45FB25-0x45FB64).
// playing_time_hitters picks the hitters' four (100 the game's; 1 rounded down, 2 bench friendly, 3 strict: the
// Launcher's choices, news05.HITTER_MARKS; 0 custom, playing_time_custom_1-4 in hundredths), playing_time_pitchers
// makes the pitchers' its percent of themselves (0 custom: playing_time_custom_ace/starter/spot/relief, each table's
// mark by the 40th game, the rest of its row scaled to match); once the image is in memory and before it runs, and
// only while the tables hold the game's values.
void PlayingTime() {
    const uint32_t hit = tools::g_playing_time_hitters,
                   pit = tools::g_playing_time_pitchers ? std::clamp<uint32_t>(tools::g_playing_time_pitchers, 25, 200)
                                                        : 100;
    static const float kPa[4] = {4.2f, 3.5f, 2.65f, 1.35f};
    static const float kChoices[3][4] = {{4.0f, 3.0f, 2.0f, 1.0f}, {3.5f, 2.5f, 1.5f, 0.5f}, {4.4f, 3.8f, 3.0f, 1.5f}};
    static const uint8_t kPit[36] = {1, 4, 8, 12, 16, 20, 24, 28, 32, 1, 3, 7, 10, 13, 17, 20, 23, 27,
                                     1, 1, 3, 5, 7, 9, 11, 13, 15, 1, 7, 16, 25, 34, 43, 52, 60, 68};
    bool own = std::memcmp(kernel::HostPtr(0x5AF164), kPa, sizeof(kPa)) == 0 &&
               std::memcmp(kernel::HostPtr(0x5AF174), kPit, sizeof(kPit)) == 0;
    if (!own) {
        if (hit != 100 || pit != 100) LOGR("playing time: the tables aren't the game's; left alone");
        return;
    }
    const uint32_t* custom_hit[4] = {&tools::g_pt_custom[0], &tools::g_pt_custom[1], &tools::g_pt_custom[2],
                                     &tools::g_pt_custom[3]};
    bool hit_custom = hit == 0 && *custom_hit[0] && *custom_hit[1] && *custom_hit[2] && *custom_hit[3];
    if ((hit >= 1 && hit <= 3) || hit_custom) {
        for (int i = 0; i < 4; i++) {
            float v = hit_custom ? float(*custom_hit[i]) / 100.0f : kChoices[hit - 1][i];
            uint32_t bits;
            std::memcpy(&bits, &v, 4);
            kernel::W32(0x5AF164 + 4 * i, bits);
        }
    }
    const uint32_t* cp = &tools::g_pt_custom[4];
    bool pit_custom = tools::g_playing_time_pitchers == 0 && cp[0] && cp[1] && cp[2] && cp[3];
    if (pit_custom) {  // (each row scaled so its mark at the 40th game, column 2, is the one asked)
        auto* p = static_cast<uint8_t*>(kernel::HostPtr(0x5AF174));
        for (int r = 0; r < 4; r++)
            for (int c = 0; c < 9; c++)
                p[9 * r + c] = uint8_t(std::clamp(
                    int(kPit[9 * r + c] * double(std::min<uint32_t>(cp[r], 255)) / kPit[9 * r + 2] + 0.5), 1, 255));
    } else if (pit != 100) {
        auto* p = static_cast<uint8_t*>(kernel::HostPtr(0x5AF174));
        for (int i = 0; i < 36; i++) p[i] = uint8_t(std::clamp(int(kPit[i] * int(pit) / 100.0 + 0.5), 1, 255));
    }
    if ((hit >= 1 && hit <= 3) || hit_custom || pit != 100 || pit_custom)
        LOGR("playing time: hitters' choice %u, pitchers %u%% of the game's marks", hit, pit);
}

}  // namespace dynastydata
