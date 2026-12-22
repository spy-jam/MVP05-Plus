// The majors' standings in the running game (at a fixed distance from the loaded attrib.dat, dbtools.cpp), projected
// to 162 games. tools/saves/standings_patcher.py does the same from the Launcher.
#include "standings.h"

#include <algorithm>
#include <cstring>
#include <cmath>

#include "dbtools.h"
#include "kernel/kernel.h"

namespace standings {

const char* const kTeamNames[kTeams] = {"ANA", "OAK", "SEA", "TEX", "CWS", "CLE", "DET", "KC",  "MIN", "BAL",
                                        "BOS", "NYY", "TB",  "TOR", "ARI", "COL", "LAD", "SD",  "SF",  "CHC",
                                        "CIN", "HOU", "MIL", "PIT", "STL", "ATL", "FLA", "WAS", "NYM", "PHI"};

namespace {

constexpr uint32_t kBytes = kTeams * 4;

// the 120 bytes read as the majors' standings of a season of season_games: every win is another club's loss, so the
// two totals are equal, and each club has played at least half the season. format 'A' before the All-Star break
// (W L 0 0), 'B' after it (W L for each half)
bool Checked(const uint8_t* d, int season_games, char& format, std::array<Record, kTeams>& recs) {
    int wins = 0, losses = 0;
    bool second = false;
    for (int i = 0; i < kTeams; i++, d += 4) {
        recs[i] = {d[0] + d[2], d[1] + d[3]};
        int gp = recs[i].wins + recs[i].losses;
        if (gp < 1 || gp * 2 < season_games || gp > 163) return false;
        wins += recs[i].wins, losses += recs[i].losses;
        second |= d[2] || d[3];
    }
    format = second ? 'B' : 'A';
    return wins == losses;
}

}  // namespace

bool Find(int season_games, Table& out) {
    Table t;
    t.va = dbtools::StandingsVa();
    if (!StillThere(season_games, t)) return false;
    out = t;
    return true;
}

bool StillThere(int season_games, Table& t) {
    char f = 0;
    std::array<Record, kTeams> recs;
    if (!t.va || !Checked(static_cast<const uint8_t*>(kernel::HostPtr(t.va)), season_games, f, recs) ||
        (t.format && f != t.format))
        return false;
    t.format = f;
    t.records = recs;
    return true;
}

Record Project(Record r) {
    int gp = r.wins + r.losses;
    if (!gp) return {kFullSeason / 2, kFullSeason / 2};
    // Python's round: halves to even
    int w = int(std::nearbyint(double(r.wins) / gp * kFullSeason));
    w = std::clamp(w, 0, kFullSeason);
    return {w, kFullSeason - w};
}

bool Write(int season_games, Table& t) {
    if (!StillThere(season_games, t)) return false;
    uint8_t out[kBytes] = {};
    for (int i = 0; i < kTeams; i++) {
        Record p = Project(t.records[i]);
        if (t.format == 'B') {
            int w1 = p.wins / 2, l1 = p.losses / 2;
            out[i * 4] = uint8_t(w1);
            out[i * 4 + 1] = uint8_t(l1);
            out[i * 4 + 2] = uint8_t(p.wins - w1);
            out[i * 4 + 3] = uint8_t(p.losses - l1);
        } else {
            out[i * 4] = uint8_t(p.wins);
            out[i * 4 + 1] = uint8_t(p.losses);
        }
    }
    std::memcpy(kernel::HostPtr(t.va), out, kBytes);
    return true;
}

}  // namespace standings
