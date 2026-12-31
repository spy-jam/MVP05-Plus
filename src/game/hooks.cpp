// Hooks for default.xbe. A strong definition replaces the recompiled function at that address, for example:
//
// #include "xdk/hle.h"
//
// X86_EXTERN_FUNC(__imp__sub_00012345);
// X86_FUNC(sub_00012345) {
//     __imp__sub_00012345(ctx, base);  // the original
// }

#include <algorithm>
#include <atomic>
#include <bit>
#include <cstdint>
#include <map>
#include <mutex>
#include <string>
#include <vector>
#include <random>
#include <cmath>
#include <cstring>
#include <chrono>
#include <filesystem>
#include <fstream>

#include "core/log.h"
#include "kernel/kernel.h"
#include "kernel/memory.h"
#include "xdk/hle.h"
#include "../common/draft_class.h"
#include "../common/tools_overlay.h"
#include "season_end.h"
#include "app/app.h"

// Short seasons. The game's season length for a league (cdecl, its level: 0 and 1 the majors, 2 and 3 AAA, 4 AA,
// 5 to 9 A ball; 162, 144, 142 and 140 games) is what the standings code measures a season against: games left,
// and whether the regular season is over (it's asked at 0x466692 and 0x467008 for a team, at 0x49174D for a league,
// and for the halves through 0x1AEC10). The majors are given the schedule's own length (counted from schedule.big
// when the game starts, src/common/season_length.cpp), so a short season ends by itself.
//
// A dynasty keeps the season it's playing in its save, so a schedule switched in the Launcher part-way through a
// season only starts with the next one, and until then the installed schedule.big says the wrong length. The season
// being played is in memory: the schedule set at [[0x6572A0]+0x28] holds the four levels' schedules (the majors'
// first), each {capacity, games, records}, a record 28 bytes with the home team's id at +4 and the road team's at
// +0x10 (0x463C00 counts a team's games left that way). When the majors' has 30 teams all playing the same 12 to
// 162 games (the two All-Star teams, one game each, aside), that is the season's length, and it's kept through the
// playoffs, whose schedule is only the series. Otherwise it's the installed schedule's.
//
// Spring training is played from the same slot (mlbspr_1.dat: 30 teams, 22 games each), and must not be taken for a
// 22-game season. Its loader (0x477500) empties the three minor-league schedules, which a season's loader (0x4775C0)
// fills (2,160 games in AAA), so a majors' schedule only counts as a season when AAA's has games too. In spring
// training the length is the installed schedule's: the season about to be loaded from it.
namespace {
bool InHeap(uint32_t va, uint32_t n) {
    return va >= 0x80000000u && va - 0x80000000u < mem::kPhysicalSize && n <= mem::kPhysicalSize - (va - 0x80000000u);
}
uint32_t CountSchedule(uint32_t records, uint32_t count) {
    std::map<uint32_t, uint32_t> games;
    for (uint32_t i = 0; i < count; i++) {
        uint32_t home = kernel::R32(records + i * 28 + 4), road = kernel::R32(records + i * 28 + 0x10);
        if (home == road) return 0;
        games[home]++;
        games[road]++;
        if (games.size() > 32) return 0;
    }
    uint32_t teams = 0, length = 0;
    for (auto& [team, n] : games) {
        if (n == 1) continue;  // an All-Star team
        if (length && n != length) return 0;
        length = n;
        teams++;
    }
    return teams == 30 && length >= 12 && length <= 162 ? length : 0;
}
uint32_t SeasonGames() {
    static uint32_t key[6] = {}, counted = 0, last_good = 0;
    uint32_t mgr = kernel::R32(0x6572A0), set = InHeap(mgr, 0x2C) ? kernel::R32(mgr + 0x28) : 0;
    uint32_t sched = InHeap(set, 8) ? kernel::R32(set) : 0;
    if (!InHeap(sched, 12)) {  // no season in memory (the menus, an exhibition): nothing kept from the last one
        key[0] = 0;
        last_good = 0;
        return tools::g_season_games;
    }
    uint32_t count = kernel::R32(sched + 4), records = kernel::R32(sched + 8);
    if (count < 2 || count > 2600 || !InHeap(records, count * 28)) return last_good ? last_good : tools::g_season_games;
    uint32_t aaa = kernel::R32(set + 4), minors = InHeap(aaa, 12) ? kernel::R32(aaa + 4) : 0;
    uint32_t now[6] = {sched, count, records, kernel::R32(records + 4) ^ kernel::R32(records + 0x10),
                       kernel::R32(records + (count - 1) * 28 + 4) ^ kernel::R32(records + (count - 1) * 28 + 0x10),
                       minors};
    if (std::memcmp(now, key, sizeof key) != 0) {
        std::memcpy(key, now, sizeof key);
        counted = CountSchedule(records, count);
        if (counted && (minors < 360 || minors > 2600)) {  // spring training: the season to come
            counted = 0;
            last_good = 0;
        }
        if (counted && counted != last_good) {
            if (counted != tools::g_season_games)
                LOGR("season length: the season being played has %u games a team (the installed schedule: %u, from "
                     "the next season)", counted, tools::g_season_games);
            else
                LOGR("season length: the season being played has %u games a team", counted);
        }
        if (counted) last_good = counted;
    }
    return last_good ? last_good : tools::g_season_games;
}
}  // namespace
X86_EXTERN_FUNC(__imp__sub_0019D190);
X86_FUNC(sub_0019D190) {
    uint32_t level = kernel::R32(ctx.esp + 4);
    __imp__sub_0019D190(ctx, base);
    uint32_t games = SeasonGames();
    if ((level == 0 || level == 1) && ctx.eax == 162 && games >= 12 && games < 162) {
        LOG_FIRST(1, "short season: the majors' season is %u games", games);
        ctx.eax = games;
    }
}

// Dynasty goals in a short season. A team's goals live in an object of 32 records (vtable 0x5B8BCC; record i at
// +4 + 12*i: on/off byte, then X at +8 and Y at +12; names in the "gol" tuning group at 0x637EA8: XCyYoung,
// TopXCyYoung, ..., WinX@Home, WinX@Away, XHRsforTeam, WinPct, WinX, ..., XHRsYplayers, XWinsbyYP, ...). The targets
// are sized for 162-game seasons. The functions that read them for the goals screen, their text and whether a goal
// is met (all thiscall on that object) see the counting targets scaled by the season's length while they run; the
// object itself (and so the save) keeps the game's numbers. The win-percentage goal is checked as wins against
// X * 486 (three 162-game seasons, 0x5B8C30): while the check runs, its X is scaled the same way.
namespace {

constexpr uint32_t kGoalVtable = 0x5B8BCC;
constexpr uint32_t kCounting[] = {9, 10, 12, 14, 27, 28};  // WinX@Home, WinX@Away, XHRsforTeam, WinX, XHRsYplayers,
                                                           // XWinsbyYP (X: home/road/total wins, HRs, a pitcher's wins)
constexpr uint32_t kWinPct = 13;
thread_local int g_goal_depth = 0;

uint32_t GoalAt(uint32_t obj, uint32_t i) { return obj + 8 + 12 * i; }

struct ScaledGoals {
    uint32_t obj = 0;
    uint32_t saved[8] = {};
    bool pct = false;
    ScaledGoals(uint32_t o, bool with_pct) {
        uint32_t games = SeasonGames();
        if (g_goal_depth++ || games < 12 || games >= 162 || kernel::R32(o) != kGoalVtable) return;
        obj = o;
        pct = with_pct;
        int k = 0;
        for (uint32_t i : kCounting) {
            uint32_t at = GoalAt(obj, i), x = kernel::R32(at);
            saved[k++] = x;
            if (x > 0 && x < 100000) {
                uint32_t s = uint32_t((uint64_t(x) * games + 81) / 162);
                kernel::W32(at, s ? s : 1);
            }
        }
        if (pct) {
            uint32_t at = GoalAt(obj, kWinPct), bits = kernel::R32(at);
            saved[k] = bits;
            float f;
            std::memcpy(&f, &bits, 4);
            f = f * float(games) / 162.0f;
            std::memcpy(&bits, &f, 4);
            kernel::W32(at, bits);
        }
        LOG_FIRST(1, "short season: dynasty goals' counting targets scaled to %u games", games);
    }
    ~ScaledGoals() {
        g_goal_depth--;
        if (!obj) return;
        int k = 0;
        for (uint32_t i : kCounting) kernel::W32(GoalAt(obj, i), saved[k++]);
        if (pct) kernel::W32(GoalAt(obj, kWinPct), saved[k]);
    }
};

}  // namespace

// whether a goal is met (goal, value): the counting targets and the win percentage's
X86_EXTERN_FUNC(__imp__sub_001DC8C0);
X86_FUNC(sub_001DC8C0) {
    ScaledGoals s(ctx.ecx, true);
    __imp__sub_001DC8C0(ctx, base);
}
// a goal's progress
X86_EXTERN_FUNC(__imp__sub_001DC960);
X86_FUNC(sub_001DC960) {
    ScaledGoals s(ctx.ecx, false);
    __imp__sub_001DC960(ctx, base);
}
// a goal's text ("Win %1 Total %2 Games")
X86_EXTERN_FUNC(__imp__sub_001DCB10);
X86_FUNC(sub_001DCB10) {
    ScaledGoals s(ctx.ecx, false);
    __imp__sub_001DCB10(ctx, base);
}
// the goals screen's line for a goal, and its progress figure
X86_EXTERN_FUNC(__imp__sub_001F63E0);
X86_FUNC(sub_001F63E0) {
    ScaledGoals s(ctx.ecx, false);
    __imp__sub_001F63E0(ctx, base);
}
X86_EXTERN_FUNC(__imp__sub_001F6650);
X86_FUNC(sub_001F6650) {
    ScaledGoals s(ctx.ecx, false);
    __imp__sub_001F6650(ctx, base);
}

// Awards in a short season (award_full_season, Dynasty Adjustments, on by default). The award scores add counting
// numbers (a hitter's R + RBI + SB, a pitcher's IP / 3 + 3 SV + 10 W, Rolaids' saves, wins, losses and blown saves,
// the club's wins) to rates (100 OPS, 50 K/IP, 100 W%, -50 ERA) that don't shrink with the season, so in 64 games a
// reliever's rates outweigh a hitter's whole season far more than in 162. While the scoring runs (0x483600 and the
// hitters' score 0x45D810), the counting numbers it reads are given as if over 162 games: each read below, by where
// it returns to. The minimums stay as they were, since the plate appearances and innings they count and the club's
// games they're measured against are scaled alike, and so do the rookie test's games and every rate. Nothing is
// written: the stats, the race emails' figures and the save keep the real numbers.
namespace {
bool ScaledAwardRead(uint32_t ret) {
    switch (ret) {
    case 0x48388E:  // 0x1CA0D0 IP (Gold Glove, pitchers)
    case 0x483907:  // 0x1C9A00 plate appearances (Gold Glove)
    case 0x48397F:  // the same (Silver Slugger)
    case 0x483ABE:  // the same (hitters)
    case 0x483B26:  // 0x1CA0D0 IP (pitchers)
    case 0x483BD3:  // W
    case 0x483BE7:  // SV
    case 0x483C4E:  // 0x1CA260 SO (over IP: the rate unchanged)
    case 0x483D05:  // 0x1CA0D0 L (Rolaids)
    case 0x483D43:  // blown saves (Rolaids)
    case 0x45D828:  // 0x1C98E0 R
    case 0x45D83E:  // 0x1C9A00 RBI
    case 0x45D872:  // 0x1C98E0 SB
        return true;
    }
    return false;
}
uint32_t AwardScale(uint32_t v) {
    uint32_t games = SeasonGames();
    if (!tools::g_award_full_season || games < 12 || games >= 162 || v > 2000) return v;
    return uint32_t((uint64_t(v) * 162 + games / 2) / games);
}
}  // namespace

// The 40/40 goal (FortyForty) has no X: the goal tracker (db_sec, 0x499987/0x499996) reads a player's season
// home runs and stolen bases (0x1C9A00, 0x1C98E0) and compares each with a fixed 40. For those two reads only, a
// short season's totals are given as if over 162 games, so 40/40 means 11/11 in a 46-game season. The total given is
// the highest target that ScaledGoals rounds to it, so a goal is met at exactly the number the goals screen shows
// (v x 162 / games, cut to a whole number, fell a point short of the target about half the time).
namespace {
uint32_t As162(uint32_t v) {
    uint32_t games = SeasonGames();
    if (games < 12 || games >= 162 || v == 0 || v > 1000) return v;
    return uint32_t((uint64_t(v) * 162 + 80) / games);
}
}  // namespace
//
// The two per-player goals count players in the same tracker: "X home runs by Y players" (goal 27, 0x49A2F8) reads
// each player's home runs (0x1C9A00, returning to 0x49A33A) and "X wins by Y pitchers" (goal 28, 0x4999CD) each
// pitcher's wins (0x1CA0D0, returning to 0x499A15), and compares them with the goal's X, which the tracker takes
// straight from the goal object (0x4998C1), not through the readers above that scale it. So those two reads are
// given as if over 162 games too: with X 20 shown as 8 in a 64-game season, 8 home runs count.
X86_EXTERN_FUNC(__imp__sub_001C9A00);
X86_FUNC(sub_001C9A00) {
    uint32_t ret = kernel::R32(ctx.esp);
    __imp__sub_001C9A00(ctx, base);
    if (ret == 0x499987 || ret == 0x49A33A) ctx.eax = As162(ctx.eax);
    else if (ScaledAwardRead(ret)) ctx.eax = AwardScale(ctx.eax);
}
X86_EXTERN_FUNC(__imp__sub_001CA0D0);
X86_FUNC(sub_001CA0D0) {
    uint32_t ret = kernel::R32(ctx.esp);
    __imp__sub_001CA0D0(ctx, base);
    if (ret == 0x499A15) ctx.eax = As162(ctx.eax);
    else if (ScaledAwardRead(ret)) ctx.eax = AwardScale(ctx.eax);
}
X86_EXTERN_FUNC(__imp__sub_001C98E0);
X86_FUNC(sub_001C98E0) {
    uint32_t ret = kernel::R32(ctx.esp);
    __imp__sub_001C98E0(ctx, base);
    if (ret == 0x499996) ctx.eax = As162(ctx.eax);
    else if (ScaledAwardRead(ret)) ctx.eax = AwardScale(ctx.eax);
}

// The win-percentage goal's progress figure (db_sec 0x49A02B: goal 13 in the goal tracker) is wins over the games
// of the contract so far, counted as 162 for each finished season (imul edi,edi,0xA2 at 0x49A083) plus this
// season's games played (0x1ACF30, returning to 0x49A092). With edi still holding the finished seasons' 162s when
// that call returns, they are made the season's length instead, so a 46-game dynasty shows wins over 46s.
X86_EXTERN_FUNC(__imp__sub_001ACF30);
X86_FUNC(sub_001ACF30) {
    uint32_t ret = kernel::R32(ctx.esp);
    __imp__sub_001ACF30(ctx, base);
    uint32_t games = SeasonGames();
    if (ret == 0x49A092 && games >= 12 && games < 162 && ctx.edi % 162 == 0 && ctx.edi <= 162 * 2)
        ctx.edi = ctx.edi / 162 * games;
    // the award scores' club wins and losses (0x483843, 0x483857; returned as a float in st0)
    if ((ret == 0x483848 || ret == 0x48385C) && tools::g_award_full_season && games >= 12 && games < 162)
        ctx.st[ctx.top & 7] = ctx.st[ctx.top & 7] * 162.0 / games;
}

// Pitchers' stamina between games. The dynasty keeps every pitcher's current stamina in "pitcher.dat", a table
// (vtable 0x5ADC04, records of 20 bytes at [this+0x24], count at [this+0x20]) whose field 27 is the current stamina
// (bits 7..13 of the record's word at +0x10; field 0 is the stamina rating, the most it can be). The game gives each
// pitcher back about a quarter of his rating every day (10 + 15% of it: 24 a day at 97), so a 100-pitch start is
// gone in two days and relievers are never tired. Every write of field 27 goes through SetField (0x19FB30, thiscall:
// field, record, value); for pitcher.dat (the only table that big; the in-game teams' copies have 25) a rise is cut
// to pitcher_recovery percent of itself. Drops (pitching) are left alone, and so are the two refills to the full
// rating (new season, 0x1A5997 and 0x1C122C).
namespace {
constexpr uint32_t kStaminaTable = 0x5ADC04, kCurrentStamina = 27;
}  // namespace
X86_EXTERN_FUNC(__imp__sub_0019FB30);
X86_FUNC(sub_0019FB30) {
    uint32_t self = ctx.ecx, ret = kernel::R32(ctx.esp), field = kernel::R32(ctx.esp + 4),
             rec = kernel::R32(ctx.esp + 8), value = kernel::R32(ctx.esp + 12);
    if (field == kCurrentStamina && kernel::R32(self) == kStaminaTable) {
        uint32_t count = kernel::R32(self + 0x20);
        if (rec < count) {
            uint32_t base_rec = kernel::R32(self + 0x24) + rec * 20;
            int old = int((kernel::R32(base_rec + 0x10) >> 7) & 0x7F), now = std::clamp(int(value), 0, 127);
            int pct = int(std::min<uint32_t>(tools::g_pitcher_recovery, 100));
            bool big = count >= 100, refill = ret == 0x1A5997 || ret == 0x1C122C;
            static std::mutex m;  // which code writes it, for checking: the first 6 writes from each place
            static std::map<uint32_t, int> seen;
            {
                std::lock_guard<std::mutex> lock(m);
                if (seen[ret]++ < 6)
                    LOGR("stamina: field 27 set from %08X (table of %u, record %u): %d -> %d%s", ret, count, rec, old,
                         now, big && !refill && pct < 100 && now > old ? " (recovery cut)" : "");
            }
            if (big && !refill && pct < 100 && now > old) {
                int scaled = old + ((now - old) * pct + 50) / 100;
                if (scaled == old) scaled = old + 1;
                kernel::W32(ctx.esp + 12, uint32_t(scaled));
            }
        }
    }
    __imp__sub_0019FB30(ctx, base);
}

// Happiness log: EA's HappyTrack record (0x49D640, cdecl, eax the day: days from 1948-01-01, then the team
// chemistry of your MLB, AAA, AA and A clubs and their winning percentages as floats, then the grade of your last
// game), called once a day by 0x4A2280 while HappyTrack runs (see RunToolRequests). Each new day is written to
// happiness-log.csv beside the exe; the game's count is kept from reaching its 1000, where it would write its
// HappyTrack.csv through the Xbox file system.
X86_EXTERN_FUNC(__imp__sub_0049D640);
X86_FUNC(sub_0049D640) {
    static uint32_t last_day = 0;
    uint32_t day = ctx.eax;
    if (tools::g_happiness_debug && day && day != last_day) {
        last_day = day;
        float v[8];
        for (int i = 0; i < 8; i++) {
            uint32_t bits = kernel::R32(ctx.esp + 4 + 4 * i);
            std::memcpy(&v[i], &bits, 4);
        }
        int grade = int(kernel::R32(ctx.esp + 36));
        using namespace std::chrono;
        year_month_day d{sys_days{year{1948} / January / 1} + days{int(day) - 1}};
        std::filesystem::path path = app::ExeDir() / "happiness-log.csv";
        bool fresh = !std::filesystem::exists(path);
        std::ofstream f(path, std::ios::app);
        if (f) {
            if (fresh) f << "Date,MLB chemistry,MLB win%,AAA chemistry,AAA win%,AA chemistry,AA win%,Grade\n";
            char line[160];
            std::snprintf(line, sizeof line, "%04d-%02u-%02u,%.1f,%.3f,%.1f,%.3f,%.1f,%.3f,%d\n", int(d.year()),
                          unsigned(d.month()), unsigned(d.day()), v[0], v[4], v[1], v[5], v[2], v[6], grade);
            f << line;
        }
    }
    __imp__sub_0049D640(ctx, base);
    if (kernel::R32(0x6586A0) >= 900) kernel::W32(0x6586A0, 0);
}

// Team chemistry's effect (Dynasty Adjustments). At each game's start 0x1D1087 calls 0x1B4870 (thiscall on the
// in-game team, its one caller) with your club's chemistry as -1..1 (0x1B5940: (chemistry / 100 - 0.5) x 2, the other
// club's negated); it moves five of each player's ratings by that x 0.1 x 0.7, up to 7%, when the game's Team
// Chemistry Effect option is on ([[db+4]+0x1F8]). chemistry_effect (percent, 100 the game's) scales the -1..1.
X86_EXTERN_FUNC(__imp__sub_001B4870);
X86_FUNC(sub_001B4870) {
    uint32_t pct = tools::g_chemistry_effect;
    if (pct != 100 && pct <= 300) {
        uint32_t bits = kernel::R32(ctx.esp + 4);
        float v;
        std::memcpy(&v, &bits, 4);
        v *= float(pct) / 100.0f;
        std::memcpy(&bits, &v, 4);
        kernel::W32(ctx.esp + 4, bits);
    }
    __imp__sub_001B4870(ctx, base);
}

// Closers' playing time (experimental). The role a pitcher's playing time earns (0x45FAD0, cdecl: the rotation flag, then
// his save chances a team game as a float, ...; ebx his starts; FORMAT_NOTES "Player mood") makes him a Closer at
// 0.2 save chances a game (0x58E688, a 0.2 the game uses for other things too, so it isn't changed). The ratio is
// scaled instead, so the setting's mark (playing_time_closers, hundredths) acts as the 0.2. Both callers, the role
// part (0x45FC4B) and the individual part (0x474272), go through here.
X86_EXTERN_FUNC(__imp__sub_0045FAD0);
X86_FUNC(sub_0045FAD0) {
    uint32_t mark = tools::g_playing_time_closers;
    if (mark && mark != 20 && mark <= 100) {
        uint32_t bits = kernel::R32(ctx.esp + 8);
        float ratio;
        std::memcpy(&ratio, &bits, 4);
        ratio *= 20.0f / float(mark);
        std::memcpy(&bits, &ratio, 4);
        kernel::W32(ctx.esp + 8, bits);
    }
    __imp__sub_0045FAD0(ctx, base);
}

// Injury length. The dynasty keeps every player's injury in "attrib.dat" (vtable 0x5ADCC4, records of 60 bytes at
// [this+0x24], count at [this+0x20]): field 30 is the injury's kind and field 31 (the record's byte at +0x14, set to
// 255 at most) the days left. A new injury's days are written through SetField (0x1A1CA0, thiscall: field, record,
// value) from the game just played (0x1BE8EA), a suspension's games from 0x1CDC55, and the days count down from there.
// A rise of field 31 in attrib.dat (the in-game teams' copies are far smaller) is made injury_length percent of itself,
// but not a suspension's, nor a trainer's lengthening (0x1C6EF1: worked out from days already made that percent).
// injury_season: in a season shorter than 162 games a new injury's days (not a suspension's) are first scaled to the
// season (x games / 162, at least 1), so a 365-day injury (which the daily count skips: 0x460830 leaves 365 and up)
// becomes one that counts down and ends in the same share of the season.
// energy_use: the day's energy loss (the same write, when a day's wear is a game or more: round(2 x (wear - 1))) is
// made energy_use percent of itself, at least 0. Losses are what tire the regulars the CPU then rests.
// energy_recovery: the day's energy gain (field 29, written by 0x460830 once a day for every player: up to +30 on a day
// off, less after playing) is made energy_recovery / 30 of itself (energy_recovery is a day off's gain), at most 100.
// Losses are left alone.
namespace {
constexpr uint32_t kAttribTable = 0x5ADCC4, kInjuryDays = 31, kEnergy = 29;
constexpr uint32_t kSuspension = 0x1CDC58;  // the write of a suspension's days (0x1BEB60's), not an injury's
constexpr uint32_t kDailyEnergy = 0x4609F4;  // the day's energy change (0x460830): w = playedtoday / 16, + 30 x (1 - w)
// Trainers (dynasty_trainer). After a game in a dynasty or owner mode, 0x1C6C20 changes each new injury's days by the
// club's trainer (staff rating 0x0A, 36 when he isn't found): days - trunc(random x 0.4 x days x f), f = (rating - 70) /
// 30 at 70 or more, (rating - 70) / 34 under it, at least 1 day, written here (field 31) from 0x1C6EF1. In a dynasty,
// with dynasty_trainer 40-100, that write is made again from the days before it with every club's trainer at that
// rating (70: no change). Owner mode keeps the game's.
constexpr uint32_t kTrainerDays = 0x1C6EF1;
bool InOwnerMode(X86Context& ctx) {
    uint32_t saved_ecx = ctx.ecx;
    bool owner = (kernel::CallGuest(ctx, 0x20DF10, {}) & 0xFF) != 0;  // the owner-mode test (game mode 13)
    ctx.ecx = saved_ecx;
    return owner;
}
}  // namespace
X86_EXTERN_FUNC(__imp__sub_001A1CA0);
X86_FUNC(sub_001A1CA0) {
    uint32_t self = ctx.ecx, ret = kernel::R32(ctx.esp), field = kernel::R32(ctx.esp + 4),
             rec = kernel::R32(ctx.esp + 8), value = kernel::R32(ctx.esp + 12);
    uint32_t pct = std::min<uint32_t>(tools::g_injury_length, 400);
    uint32_t trainer = tools::g_dynasty_trainer;
    if (field == kInjuryDays && ret == kTrainerDays && trainer >= 40 && trainer <= 100 &&
        kernel::R32(self) == kAttribTable && !InOwnerMode(ctx)) {
        uint32_t saved_ecx = ctx.ecx;
        ctx.ecx = self;
        int before = int(kernel::CallGuest(ctx, 0x1A16A0, {kInjuryDays, rec}));
        ctx.ecx = saved_ecx;
        if (before > 0 && before < 1000) {
            static std::mt19937 rng{std::random_device{}()};
            double f = trainer >= 70 ? (int(trainer) - 70) / 30.0 : (int(trainer) - 70) / 34.0;
            double share = std::uniform_real_distribution<double>(0.0, 1.0)(rng);
            int days = std::max(1, before - int(share * 0.4 * before * f));  // (truncated toward 0, as the game's)
            LOG_FIRST(3, "trainers: an injury's %d days made %d (the game's %u), every club's trainer at %u", before,
                      days, value, trainer);
            value = uint32_t(days);
            kernel::W32(ctx.esp + 12, value);
        }
    }
    if (field == kEnergy && ret == kDailyEnergy && kernel::R32(self) == kAttribTable && tools::g_energy_recovery != 30 &&
        tools::g_energy_recovery >= 1 && tools::g_energy_recovery <= 100) {
        uint32_t saved_ecx = ctx.ecx;
        ctx.ecx = self;
        int old = int(kernel::CallGuest(ctx, 0x1A16A0, {kEnergy, rec})), now = int(value);
        ctx.ecx = saved_ecx;
        if (now > old && old >= 0 && old < 100) {
            int scaled = std::clamp(old + ((now - old) * int(tools::g_energy_recovery) + 15) / 30, old + 1, 100);
            LOG_FIRST(3, "energy: a day's recovery %d -> %d made %d -> %d", old, now, old, scaled);
            kernel::W32(ctx.esp + 12, uint32_t(scaled));
        }
    }
    if (field == kEnergy && ret == kDailyEnergy && kernel::R32(self) == kAttribTable && tools::g_energy_use != 100 &&
        tools::g_energy_use >= 10 && tools::g_energy_use <= 500) {
        uint32_t saved_ecx = ctx.ecx;
        ctx.ecx = self;
        int old = int(kernel::CallGuest(ctx, 0x1A16A0, {kEnergy, rec})), now = int(kernel::R32(ctx.esp + 12));
        ctx.ecx = saved_ecx;
        if (now < old && old <= 100) {
            int scaled = std::max(0, old - int(std::lround((old - now) * tools::g_energy_use / 100.0)));
            LOG_FIRST(3, "energy: a day's loss %d -> %d made %d -> %d", old, now, old, scaled);
            kernel::W32(ctx.esp + 12, uint32_t(scaled));
        }
    }
    if (field == kInjuryDays && kernel::R32(self) == kAttribTable) {
        uint32_t count = kernel::R32(self + 0x20);
        if (rec < count && count >= 1000) {
            int old = int(kernel::G<uint8_t>(kernel::R32(self + 0x24) + rec * 60 + 0x14)), now = std::clamp(int(value), 0, 255);
            int scaled = now;
            uint32_t games = SeasonGames();
            if (tools::g_injury_season && old == 0 && now > 0 && ret != kSuspension && games >= 12 && games < 162) {
                int before = now;
                now = std::max(1, int(std::lround(now * double(games) / 162)));
                scaled = now;
                LOG_FIRST(3, "injury: a new injury's %d days made %d for a %u-game season", before, now, games);
                value = uint32_t(now);
                kernel::W32(ctx.esp + 12, value);
            }
            // (not a suspension's games, and not the trainer's lengthening, made from days already scaled here)
            if (pct != 100 && pct > 0 && now > old && ret != kSuspension && ret != kTrainerDays)
                scaled = std::clamp(old + ((now - old) * int(pct) + 50) / 100, old + 1, 255);
            static std::mutex m;
            static std::map<uint32_t, int> seen;
            {
                std::lock_guard<std::mutex> lock(m);
                if (seen[ret]++ < 6)
                    LOGR("injury: days set from %08X (record %u): %d -> %d%s", ret, rec, old, now,
                         scaled != now ? " (length changed)" : "");
            }
            if (scaled != now) kernel::W32(ctx.esp + 12, uint32_t(scaled));
        }
    }
    __imp__sub_001A1CA0(ctx, base);
}

// Tired below (energy_tired). With the game's Energy Level Effect on, a player under 60 energy loses points at each
// game's start (0x1CC4D0, the in-game copy of his ratings) and on the rating screens (0x1AE370 / 0x1AE3E0), by his
// energy's tens: contact, power and speed -10 -7 -5 -3 -2 -1 (0x5AB418), fielding -3 -2 -2 -1 -1 0 (0x5AB430). The
// energy those places read (field 29, through the table's GetField 0x1A16A0) is given to them as energy x 60 /
// energy_tired, so the losses start at energy_tired and keep the same steps across it. Nothing else reads it changed.
namespace {
bool ReadForTiredness(uint32_t ret) {
    return ret == 0x1CC50A || ret == 0x1CC5C4 || ret == 0x1CC61B || ret == 0x1AE392 || ret == 0x1AE402;
}
}  // namespace
uint32_t StanceHere(uint32_t field, uint32_t stance);  // deliveries.cpp
bool Has06Deliveries();
bool Has06Stances();
X86_EXTERN_FUNC(__imp__sub_001A16A0);
X86_FUNC(sub_001A16A0) {
    uint32_t ret = kernel::R32(ctx.esp), field = kernel::R32(ctx.esp + 4);
    __imp__sub_001A16A0(ctx, base);
    ctx.eax = StanceHere(field, ctx.eax);
    uint32_t tired = tools::g_energy_tired;
    if (field == kEnergy && tired != 60 && tired >= 10 && tired <= 100 && ReadForTiredness(ret)) {
        int energy = int(ctx.eax);
        if (energy >= 0 && energy <= 100) {
            ctx.eax = uint32_t(std::clamp(int(std::lround(energy * 60.0 / tired)), 0, 100));
            LOG_FIRST(3, "energy: %d read as %u for tiredness (tired below %u)", energy, ctx.eax, tired);
        }
    }
}

// Season awards after the regular season. The award engine (0x4947E0 by award, 0x48E590 by position, 0x483600 the
// scoring; FORMAT_NOTES "The game's league news") reads the season's numbers and each club's record through a
// table choice, 1 this season's tables and 0 last season's, and always asks for 1. When the regular season ends
// (0x1CCD90) the game hands out the awards, then moves this season's tables to last season's and empties this
// season's, which from then on hold the playoffs alone, and the club records the playoff records. So the Awards
// screen (0x498900), and any award run after that, picks from the playoff games: with a club's games as its playoff
// games, a reliever with a few scoreless innings qualifies and beats a full season (a club out of the playoffs has
// 0-0 and no numbers). Once the regular season in memory is over or not yet begun (the majors' schedule is the
// playoffs, or spring training, or a season with no game played), these award calls are given table 0: the season
// just played, its numbers and its final records, kept there until the next one starts.
namespace {
bool AwardsFromSeasonPlayed() {
    uint32_t mgr = kernel::R32(0x6572A0), set = InHeap(mgr, 0x2C) ? kernel::R32(mgr + 0x28) : 0;
    uint32_t sched = InHeap(set, 8) ? kernel::R32(set) : 0;
    if (!InHeap(sched, 12)) return false;  // no season in memory: left as the game has it
    uint32_t count = kernel::R32(sched + 4), records = kernel::R32(sched + 8);
    if (count < 2 || count > 2600 || !InHeap(records, count * 28)) return false;
    uint32_t aaa = kernel::R32(set + 4), minors = InHeap(aaa, 12) ? kernel::R32(aaa + 4) : 0;
    if (!CountSchedule(records, count) || minors < 360 || minors > 2600) return true;  // playoffs, spring training
    for (uint32_t i = 0; i < count; i++)  // (a game's innings, bits 27-31 of its first word, 0 until it's played)
        if (kernel::R32(records + i * 28) >> 27) return false;
    return true;  // a new season not yet begun
}
bool FromAwardEngine(uint32_t ret) {  // 0x4947E0, the season's end (0x498540) and the Awards screen (0x498900)
    return (ret >= 0x4947E0 && ret < 0x494C10) || (ret >= 0x498540 && ret < 0x499030);
}
void NoteAwardTables() {
    static std::atomic<int> said{0};
    if (said.fetch_add(1) < 3) LOGR("awards: the regular season is over, so the awards read the season just played");
}
}  // namespace
X86_EXTERN_FUNC(__imp__sub_0048E590);
X86_FUNC(sub_0048E590) {  // (stdcall: award, league filter, table, position, ...)
    if (kernel::R32(ctx.esp + 12) == 1 && FromAwardEngine(kernel::R32(ctx.esp)) && AwardsFromSeasonPlayed()) {
        kernel::W32(ctx.esp + 12, 0);
        NoteAwardTables();
    }
    __imp__sub_0048E590(ctx, base);
}
X86_EXTERN_FUNC(__imp__sub_00483600);
X86_FUNC(sub_00483600) {  // (the table in ecx)
    if (ctx.ecx == 1 && FromAwardEngine(kernel::R32(ctx.esp)) && AwardsFromSeasonPlayed()) {
        ctx.ecx = 0;
        NoteAwardTables();
    }
    __imp__sub_00483600(ctx, base);
}

// Awards in a short season: the reads (helpers above the 40/40 goal's hooks).
X86_EXTERN_FUNC(__imp__sub_001CA260);
X86_FUNC(sub_001CA260) {
    uint32_t ret = kernel::R32(ctx.esp);
    __imp__sub_001CA260(ctx, base);
    if (ScaledAwardRead(ret)) ctx.eax = AwardScale(ctx.eax);
}

// The in-game League News' All-Star vote (0x4FE040: the top five at a position by the All-Star score). Its VOTES
// column is written as an empty string: 0x4FE635 copies "" (0x590510) into the cell's text through 0x2DE8FD (cdecl:
// wide destination, narrow source), returning to 0x4FE640. That cell gets the votes League News shows instead: the
// row's score (its 12-byte entry's float at +8, which [ebp-0x14] points at) x 10,000, to the thousand, with commas.
X86_EXTERN_FUNC(__imp__sub_002DE8FD);
X86_FUNC(sub_002DE8FD) {
    uint32_t ret = kernel::R32(ctx.esp), dst = kernel::R32(ctx.esp + 4);
    __imp__sub_002DE8FD(ctx, base);
    if (ret != 0x4FE640 || !dst) return;
    uint32_t at = kernel::R32(ctx.ebp - 0x14);
    if (!at) return;
    uint32_t bits = kernel::R32(at);
    float score;
    std::memcpy(&score, &bits, 4);
    if (!(score > 0.0f) || score > 100000.0f) score = 0.0f;
    long long votes = std::llround(double(score) * 10.0) * 1000;  // (x 10,000 to the thousand)
    std::string digits = std::to_string(votes), text;
    for (size_t i = 0; i < digits.size(); i++) {
        if (i && (digits.size() - i) % 3 == 0) text += ',';
        text += digits[i];
    }
    for (size_t i = 0; i <= text.size(); i++)
        kernel::G<uint16_t>(dst + 2 * uint32_t(i)) = i < text.size() ? uint16_t(text[i]) : 0;
    LOG_FIRST(1, "League News: the All-Star vote shows votes (%lld for the first row)", votes);
}

// Auto Fix Roster without a way out. The roster fixer (0x4901D0, cdecl: team; run from the injury pop-up's Auto Fix
// at 0x1C66AB, and for the computer's teams) fills the rotation in a loop: while the team has fewer than five
// starters (0x1B8C30, returning to 0x4902A5) it picks a pitcher (0x4771B0) and adds him (0x1B8DA0). When no pitcher
// can be picked (enough of the staff hurt at once, which longer injuries make likelier) nothing is added, the count
// never reaches five and the loop never ends: the game freezes. Five passes is all the loop can need, so after
// twelve the count is given as five and the fixer goes on with the starters it has.
namespace {
thread_local uint32_t g_rotation_passes = 0;
}
X86_EXTERN_FUNC(__imp__sub_004901D0);
X86_FUNC(sub_004901D0) {
    g_rotation_passes = 0;
    __imp__sub_004901D0(ctx, base);
}
X86_EXTERN_FUNC(__imp__sub_001B8C30);
X86_FUNC(sub_001B8C30) {
    uint32_t ret = kernel::R32(ctx.esp), team = kernel::R32(ctx.esp + 4);
    __imp__sub_001B8C30(ctx, base);
    if (ret == 0x4902A5 && int32_t(ctx.eax) < 5 && ++g_rotation_passes > 12) {
        LOGR("roster: Auto Fix couldn't find a fifth starter for team %u (%d in the rotation): going on without", team,
             int32_t(ctx.eax));
        ctx.eax = 5;
    }
}

// Contract prices. What a player asks for (free agents and the dynasty's own players re-signing alike) comes from
// 0x462720 (thiscall on the negotiation; ecx at entry), not from contract.csv's $ columns: the game never reads those
// (only its years, at 0x636294..0x63629C). It blends the player's current salary toward a value from his ratings,
// rounds it to the game's salary steps (0x1AC660: step * [db+0x1F8] + [db+0x1F4], db = [0x657288]) and caps it at
// step 0x2143, then writes the asking price at +4 and the least he'll take at +8. With contract_prices those two are
// made that percent of themselves, rounded to a step and capped as the game does.
X86_EXTERN_FUNC(__imp__sub_00462720);
X86_FUNC(sub_00462720) {
    uint32_t self = ctx.ecx;
    // (stdcall, 7 arguments: ?, the player, then where to put the asking price for the screen, the years, ...;
    // the function copies its asking price there as it returns, at 0x462C6B, so the copy is changed too: without
    // that the screen showed the game's price while the least he'd take was changed, spy_jam 2026-11-16)
    uint32_t asking_out = kernel::R32(ctx.esp + 12);
    static uint32_t last_self = 0, last_bits[2] = {};  // what this left there last, so it's never scaled twice
    uint32_t pre[2] = {self ? kernel::R32(self + 4) : 0, self ? kernel::R32(self + 8) : 0};
    __imp__sub_00462720(ctx, base);
    uint32_t pct = tools::g_contract_prices;
    uint32_t db = kernel::R32(0x657288);
    if (pct == 100 || pct == 0 || !self || !db) return;
    auto getf = [](uint32_t va) { uint32_t u = kernel::R32(va); float f; std::memcpy(&f, &u, 4); return f; };
    auto setf = [](uint32_t va, float f) { uint32_t u; std::memcpy(&u, &f, 4); kernel::W32(va, u); };
    float step = getf(db + 0x1F8), add = getf(db + 0x1F4);
    if (!(step > 0.0f)) return;
    // the call can leave without working a price out: then what's there is what was there (ours, when it's the same
    // negotiation), and it's left alone. So is anything that isn't a salary (under the lowest, or not a number)
    uint32_t post[2] = {kernel::R32(self + 4), kernel::R32(self + 8)};
    if (self == last_self && post[0] == pre[0] && post[1] == pre[1] && post[0] == last_bits[0] && post[1] == last_bits[1])
        return;
    float before[2], after[2];
    for (int k = 0; k < 2; k++) {
        float v = getf(self + 4 + 4 * k);
        before[k] = v;
        if (!(v >= add) || !(v < add + step * float(0x2143 + 1))) return;
        float want = v * float(pct) / 100.0f;
        int steps = int((want - add) / step + 0.5f);
        steps = std::clamp(steps, 0, 0x2143);
        after[k] = float(steps) * step + add;
    }
    for (int k = 0; k < 2; k++) setf(self + 4 + 4 * k, after[k]);
    if (asking_out >= 0x10000 && kernel::R32(asking_out) == post[0]) setf(asking_out, after[0]);
    last_self = self;
    last_bits[0] = kernel::R32(self + 4);
    last_bits[1] = kernel::R32(self + 8);
    static std::atomic<int> told{0};
    if (told.fetch_add(1) < 8)
        LOGR("contracts: asking %.0f -> %.0f, least %.0f -> %.0f (%u%%)", before[0], after[0], before[1], after[1], pct);
}

// More memory. The game puts nearly all it loads (stadiums, players, crowds) in one heap it makes at start (0x2C3BD0):
// XPhysicalAlloc (0x2D31E0) of 41 MB (40.75 MB with HD video modes), cleared and handed to the heap (0x2DB06A) with
// the size still in esi. With memory_mb = 128 the Xbox's RAM is doubled (src/common/game_info.cpp) and the heap grows
// by 56 MB of the extra 64, the rest left for what the game allocates outside it; esi is given the new size when the
// call returns, so the clearing and the heap use it too.
static void PlayerDetailPools();
X86_EXTERN_FUNC(__imp__sub_002D31E0);
X86_FUNC(sub_002D31E0) {
    uint32_t ret = kernel::R32(ctx.esp), size = kernel::R32(ctx.esp + 4);
    bool heap = ret == 0x2C3BFA && mem::kPhysicalSize >= (128u << 20) && (size == 0x2900000 || size == 0x28C0000);
    uint32_t grown = size + (56u << 20);
    if (heap) kernel::W32(ctx.esp + 4, grown);
    if (ret == 0x2C3BFA) PlayerDetailPools();  // at boot, before the pools are made
    __imp__sub_002D31E0(ctx, base);
    if (heap) {
        if (ctx.eax) {
            ctx.esi = grown;
            LOGR("memory: the game's heap is %u MB (Xbox RAM %u MB)", grown >> 20, mem::kPhysicalSize >> 20);
        } else {
            LOGE("memory: couldn't make the game's heap %u MB", grown >> 20);
        }
    }
}

// Player detail. Every character on the field (players, umpires, coaches) is drawn with a "body" from one of four
// pools, one a level of detail: 0 the most detailed (the only one with the player's own face), then 1, 2 and 3. The
// pools' sizes are the table at 0x59B358: 6, 10, 20 and 25 bodies. A character asks for a level (0x81AC0, a virtual
// of his) and gets a body from that pool through 0x12D820 (thiscall on the pools at [0x653EA0]+0x11D54: character,
// level, keys): his own from last time, else a free one, else the one least recently used if nobody has used it this
// frame or the last; when every body in the pool is in use it calls itself for the next level down (returning to
// 0x12D9A9). So only six characters are ever at full detail, and the umpires and the fielders away from the play
// are at 2 or 3 while the pitcher pitches.
//
// The pools can't be made bigger by their table. When the game boots it builds each body from the level's model
// file (models/hibody, bgbody, mebody, lobody: 0x12D640 for all four levels and 0x12DA10 for 1 to 3, from 0x12D7E0
// and 0x12F7E0), taking the file's next body each time (0x3001A0 with a running index), and the files hold exactly
// 6, 10, 20 and 25. A body past the file's last gets nothing, and the game crashes on it in the first load screen:
// that was the crash with this option when it made pool 1 55 bodies and pool 0 40 (Beta 2.5 test builds). More
// bodies would need the model file loaded again for each extra set; not done.
//
// So player_full_detail only changes what's asked for: a request for level 2 or 3 becomes one for level 1. The ten
// level 1 bodies go to the first ten who ask in a frame, and the rest fall to level 2 as the game does it itself, so
// nobody is drawn at level 3 until 36 are on the field. The call the game makes on itself for the next level down is
// left as it is (changing that one back to 1 would never end).
//
// The "importance" thresholds in datafile.big's lod tuning (xboxlod's PLAYER_LOD_*_MIN_IMPORTANCE) and the chooser
// that reads them (0x274D90, through 0x274DE0) are not what decides: nothing in the game calls that chooser.
static void PlayerDetailPools() {}  // (the pools stay the game's size: see above)

X86_EXTERN_FUNC(__imp__sub_0012D820);
X86_FUNC(sub_0012D820) {
    uint32_t ret = kernel::R32(ctx.esp), level = kernel::R32(ctx.esp + 8), give = level;
    if (tools::g_player_full_detail && (level == 2 || level == 3) && ret != 0x12D9A9) {
        give = 1;
        kernel::W32(ctx.esp + 8, give);
    }
    static std::atomic<uint32_t> asked[5], given[5], fell{0}, calls{0};
    if (level < 5 && give < 5 && calls.load() < 5000) {
        if (ret == 0x12D9A9) fell++;
        else asked[level]++, given[give]++;
        if (calls.fetch_add(1) + 1 == 5000)
            LOGR("player detail: over 5000 requests, asked for levels 0 to 3: %u, %u, %u, %u (none %u); given: %u, %u, "
                 "%u, %u; passed down a level by the game: %u",
                 asked[0].load(), asked[1].load(), asked[2].load(), asked[3].load(), asked[4].load(), given[0].load(),
                 given[1].load(), given[2].load(), given[3].load(), fell.load());
    }
    __imp__sub_0012D820(ctx, base);
}

// Rain. The game has rain (EA's debug menu has "Rain Pattern" and "Draw Rain"), but it only makes the weather object
// at four stadiums: the scene set-up at 0x128A32 calls 0x286A70 (cdecl: scene, the set-up's first argument, stadium
// number) only when the scene is a game (scene+0x6F0 == 0) and the stadium number is 0x13 or 0x39 (SBC Park, day and
// night), 0x3E (Safeco Field at night) or 0x23 (a002day); the numbers index the stadium file table at 0x62E4B0.
// 0x286A70 makes the object (kept at 0x660384, freed with the scene at 0x271F10) and resets it with 0x283AB0, which
// picks the pattern: a number 0..8, and 1 or 2 (a shower) when it is one of those, so 2 games in 9, else none (0x27CA60,
// thiscall: pattern, start now). The rain is drawn as lines by the object itself (0x27D5B0), with nothing loaded from
// the stadium, so it works anywhere.
//
// With rain = 1 every outdoor stadium gets the weather object, with the game's odds. With rain = 2 every game has
// pattern 3 (rain for the whole game) from the start: 0x27CA60 only keeps a 3 when the object's +0x3C is set, and
// only starts at once when "start now" is. The object is made from the call just before the game's check
// (0x270950, returning to 0x128A23, where edi is the scene, esi the stadium's entry and ebp the set-up's frame), and
// not in the four domes (astrdome, metrdome, olymdome, tropdome: 69 to 72 in the table). The stadiums end at 86.
X86_EXTERN_FUNC(__imp__sub_00286A70);
X86_FUNC(sub_00286A70) {
    __imp__sub_00286A70(ctx, base);
    uint32_t obj = kernel::R32(0x660384);
    if (tools::g_rain == 2 && obj) {
        uint32_t result = ctx.eax, ecx = ctx.ecx;
        kernel::W32(obj + 0x3C, 1);
        ctx.ecx = obj;
        kernel::CallGuest(ctx, 0x27CA60, {3, 1});
        ctx.ecx = ecx;
        ctx.eax = result;
        kernel::W32(0x663EC0, 3);
        LOGR("weather: rain for the whole game");
    } else if (obj) {
        LOGR("weather: the game's pattern, %u (0 none, 1 and 2 a shower)", kernel::R32(obj + 0x24));
    }
}

X86_EXTERN_FUNC(__imp__sub_00270950);
X86_FUNC(sub_00270950) {
    bool setup = kernel::R32(ctx.esp) == 0x128A23;
    __imp__sub_00270950(ctx, base);
    if (!setup || !tools::g_rain) return;
    uint32_t scene = ctx.edi, entry = ctx.esi;
    if (!scene || !entry || kernel::R32(scene + 0x6F0) != 0 || kernel::R32(0x660384)) return;
    uint32_t stadium = kernel::R32(entry);
    bool own = stadium == 0x13 || stadium == 0x39 || stadium == 0x3E || stadium == 0x23;  // the game makes these
    bool dome = stadium >= 69 && stadium <= 72;
    if (own || dome || stadium > 86) return;
    LOGR("weather: stadium %u given the game's rain", stadium);
    kernel::CallGuest(ctx, 0x286A70, {scene, kernel::R32(ctx.ebp + 8), stadium});
}

// EA's debug menu draws a few read-outs every frame while it's up (0x3324B0, from 0x2BE530 in the frame's draw
// list; the item at its +0x2484, through 0x3302A0). One takes its number from 0x2A74F0 (no arguments, a float back):
// the difference of two counters in a part of the game object at 0x65A690 that is only there during a ballgame
// ([0x65A690]+8; 0 in the menus). With that part gone it reads from address 0x54: the crash spy_jam got in the
// dynasty menus a few seconds after using the debug menu (2026-11-16). Without that part the read-out is 0.
X86_EXTERN_FUNC(__imp__sub_002A74F0);
X86_FUNC(sub_002A74F0) {
    uint32_t game = kernel::R32(0x65A690);
    if (!InHeap(game, 12) || !InHeap(kernel::R32(game + 8), 0x60)) {
        LOG_FIRST(1, "extras: a debug menu read-out given 0 (what it reads is only there during a game)");
        x87_push(ctx, 0.0);
        ::kernel::Return(ctx, 0, 0);
        return;
    }
    __imp__sub_002A74F0(ctx, base);
}

namespace savedopts {
bool NewestOptions(std::vector<uint8_t>& out, std::string& which);  // src/common/saved_options.cpp
}

// Your Options save at the start, as Options > Load would put it (the game itself starts with its own options until
// you load it). Load reads the save's data into the options database ([0x657288]) with 0x1C9410 (thiscall: the data,
// its size, which parts: 0x11 the options, which parts to skip, and a reading stream {0x5ADB30, 0}; 0x1EAA70 is the
// memory card screen's), which fills the profile's options object ([db+4], 0x1D5C00), and then sets the volumes from
// there: five floats from 0 to 1 at 0x631B64 (Broadcast, Game Sound FX, Crowd, Music, Menu Sound FX), set by 0x1804C0
// (stdcall: which, the volume, whether to keep it in the options too), from the object's bytes at +8 to +0xC.
// The menus set the volumes from the object again as they open (0x26F6B0 and others). Each player has a copy of the
// options too ([[0x65727C]+8+4n]+0x10, the same class: vtable 0x5AE724), which Load leaves alone; the menus use the
// copy of whoever pressed Start (player 2's for a second controller). So the save is read into all three: the main
// one, then each player's in its place at [db+4] for the moment of the read, keeping the player's own name (+0x200,
// 0x30 bytes: the save has the name of whoever saved it, and a player with no one there has none).
//
// When it's done:
//  * once at the start, as soon as the sound and the options are up, and when a player's copy is new
//  * and again the first time the game puts one of them back to its defaults, after which the game is left alone (a
//    later reset, or a Defaults button, works as it always has): 0x19E890 (thiscall: which volume, a float; it keeps
//    the byte) called with 0.8 for all five volumes of one copy in a frame. The memory card screen's autoload does
//    that after Press Start (0x50BDD0, in 0x527670), then sets the volumes from it (205, coming back as 206: each pass
//    through the floats rounds up), and so does 0x1AF4A0 when it makes a profile's options. A volume moved to 4 on
//    the Audio Options screen is 0.8 too, but one at a time.
namespace {
bool g_options_pending = true;
bool g_options_done = false;  // the first reset after the start handled: nothing more
uint32_t g_defaulted_obj = 0, g_defaulted_mask = 0;  // 0.8 set this frame: the copy, which of its volumes

uint32_t OptionsObject() {
    uint32_t db = kernel::R32(0x657288);
    return db ? kernel::R32(db + 4) : 0;
}

bool SoundUp() {
    uint32_t sound = kernel::R32(0x654164);
    return sound && kernel::R32(sound);
}

void SetVolumes(X86Context& ctx, const uint8_t v[5]) {
    if (!SoundUp()) return;
    for (uint32_t i = 0; i < 5; i++) {
        float f = float(v[i]) / 255.0f;
        uint32_t bits;
        std::memcpy(&bits, &f, 4);
        kernel::CallGuest(ctx, 0x1804C0, {i, bits, 0u});
    }
}

void LogVolumes(const char* what, const std::string& which, const uint8_t v[5]) {
    LOGR("options: %s %s (volumes %u %u %u %u %u of 5: Broadcast, Game Sound FX, Crowd, Music, Menu Sound FX)", what,
         which.c_str(), (v[0] + 25) / 51, (v[1] + 25) / 51, (v[2] + 25) / 51, (v[3] + 25) / 51, (v[4] + 25) / 51);
}

// the options objects to read the save into: the main one and the players' (checked to be one)
int OptionsTargets(uint32_t out[3]) {
    int n = 0;
    uint32_t main = OptionsObject();
    if (!main) return 0;
    uint32_t vtable = kernel::R32(main);
    out[n++] = main;
    uint32_t players = kernel::R32(0x65727C);
    for (uint32_t i = 0; players && i < 2; i++) {
        uint32_t holder = kernel::R32(players + 8 + 4 * i);
        uint32_t obj = holder ? kernel::R32(holder + 0x10) : 0;
        if (obj && obj != main && kernel::R32(obj) == vtable) out[n++] = obj;
    }
    return n;
}

uint32_t g_loaded[3] = {};  // the objects the save went into, or was looked for (to do it again when one is new)

// the whole save into the options, as Load does, then the volumes from them
void LoadSavedOptions(X86Context& ctx) {
    std::vector<uint8_t> data;
    std::string which;
    if (!savedopts::NewestOptions(data, which)) {
        LOGR("options: no Options save, the game's options");
        std::memset(g_loaded, 0, sizeof(g_loaded));
        OptionsTargets(g_loaded);  // (looked for these copies: not again until one is new)
        return;
    }
    uint32_t db = kernel::R32(0x657288), targets[3] = {};
    int n = OptionsTargets(targets);
    uint32_t buf = mem::AllocSystem(uint32_t(data.size())), stream = mem::AllocSystem(8);
    if (!n || !buf || !stream) {
        if (buf) mem::FreeSystem(buf);
        if (stream) mem::FreeSystem(stream);
        return;
    }
    uint32_t main = targets[0], saved_ecx = ctx.ecx;
    bool good = true;
    for (int t = 0; t < n; t++) {
        std::memcpy(kernel::HostPtr(buf), data.data(), data.size());  // (fresh each time)
        kernel::W32(stream, 0x5ADB30);
        kernel::W32(stream + 4, 0);
        kernel::W32(db + 4, targets[t]);
        uint8_t name[0x30];
        std::memcpy(name, kernel::HostPtr(targets[t] + 0x200), sizeof(name));
        ctx.ecx = db;
        uint32_t read = kernel::CallGuest(ctx, 0x1C9410, {buf, uint32_t(data.size()), 0x11u, 0u, stream});
        if (t > 0) std::memcpy(kernel::HostPtr(targets[t] + 0x200), name, sizeof(name));
        good = good && read == 0x2D3;
    }
    kernel::W32(db + 4, main);
    ctx.ecx = saved_ecx;
    mem::FreeSystem(buf);
    mem::FreeSystem(stream);
    for (int t = 0; t < 3; t++) g_loaded[t] = t < n ? targets[t] : 0;
    uint8_t v[5];
    std::memcpy(v, kernel::HostPtr(main + 8), 5);
    SetVolumes(ctx, v);
    char what[64];
    snprintf(what, sizeof(what), "loaded into %d %s%s", n, n == 1 ? "copy" : "copies (the main one and the players')",
             good ? "" : ", read an unexpected length");
    LogVolumes(what, which, v);
}

void ApplySavedOptions(X86Context& ctx) {
    if (g_options_done && !g_options_pending) return;  // (the last load can wait for the sound)
    if (g_defaulted_mask == 0x1F) {  // all five of a copy put to 0.8 this frame: back to the defaults
        uint32_t targets[3] = {};
        int n = OptionsTargets(targets);
        for (int t = 0; t < n; t++)
            if (targets[t] == g_defaulted_obj && !g_options_pending) {
                LOGR("options: %08X put back to the defaults, loading yours again (the last time)", g_defaulted_obj);
                g_options_pending = true;
                g_options_done = true;
            }
    }
    g_defaulted_obj = 0;
    g_defaulted_mask = 0;
    if (!SoundUp()) return;
    uint32_t db = kernel::R32(0x657288);
    if (!db || !kernel::R32(db + 4) || !kernel::R32(db + 0x0C)) return;
    if (!g_options_pending) {  // a player's copy that's new since (made at Press Start, say)
        uint32_t targets[3] = {};
        int n = OptionsTargets(targets);
        for (int t = 0; t < n && !g_options_pending; t++)
            g_options_pending = targets[t] != g_loaded[0] && targets[t] != g_loaded[1] && targets[t] != g_loaded[2];
        if (!g_options_pending) return;
    }
    g_options_pending = false;
    LoadSavedOptions(ctx);
}
}  // namespace

// The jukebox: which songs play is the options' 16-bit word at +0xE (a bit a song, the list's first song the lowest;
// 0xFFFF all on), saved in the Options save after the volumes (0x2CD). A dynasty or owner mode save has options of its
// own, which the game reads into the main options when it's loaded (0x1C9410, as for an Options save, with more
// parts: 0x10 is the volumes and the jukebox), so the songs you turned off come back on. After such a read (any but
// an Options save's, 0x11), the jukebox goes back to your Options save's. The volumes stay the dynasty's.
X86_EXTERN_FUNC(__imp__sub_001C9410);
X86_FUNC(sub_001C9410) {
    uint32_t flags = kernel::R32(ctx.esp + 12), skip = kernel::R32(ctx.esp + 16), stream = kernel::R32(ctx.esp + 20);
    const uint32_t buffer = kernel::R32(ctx.esp + 4), size = kernel::R32(ctx.esp + 8);
    __imp__sub_001C9410(ctx, base);
    seasonend::Saved(buffer, size, flags, skip);  // (a dynasty's: what a copy of it on the season's last day needs)
    if (flags == 0x11 || !(flags & 0x10) || (skip && !(skip & 0x10))) return;
    if (!stream || kernel::R32(stream) != 0x5ADB30) return;  // (reading a save, not writing one)
    uint32_t options = OptionsObject();
    std::vector<uint8_t> data;
    std::string which;
    if (!options || !savedopts::NewestOptions(data, which)) return;
    uint16_t mine = uint16_t(data[0x2CD] | data[0x2CE] << 8), had;
    std::memcpy(&had, kernel::HostPtr(options + 0x0E), 2);
    if (had == mine) return;
    std::memcpy(kernel::HostPtr(options + 0x0E), &mine, 2);
    LOGR("options: a save's own jukebox (%04X) replaced with your Options save's (%04X)", had, mine);
}

// The calendar's team logos are kept in a store with room for 20 teams (at the picture object's +0xF81C + 0x1CE0, 0x38
// bytes each: when it was last used at +4, then its seven pictures). Every frame a logo on screen has its team marked as
// used (0x1215B0, thiscall: the picture, the frame), but with more than 20 teams' logos asked for, one still on screen can
// be put out of the store, and marking it writes to address 4: a crash. A 162-game month has a dozen opponents at most; a
// short season's can have 20, so looking at another month and simulating crashed (seen with a 64-game April, 2026-12-29).
// A logo that isn't in the store has no team to mark: only the frame is noted.
X86_EXTERN_FUNC(__imp__sub_001215B0);
X86_FUNC(sub_001215B0) {
    const uint32_t pictures = ctx.ecx, picture = kernel::R32(ctx.esp + 4), frame = kernel::R32(ctx.esp + 8);
    ctx.ecx = pictures + 0xF81C;
    const uint32_t kept = kernel::CallGuest(ctx, 0x11B660, {picture});
    ctx.ecx = pictures;
    if (!kept) {
        LOG_FIRST(1, "calendar: a team's logo was put out of the store while on screen (more than 20 teams)");
        kernel::W32(pictures + 0x1195C, frame);
        kernel::Return(ctx, 0, 2);
        return;
    }
    __imp__sub_001215B0(ctx, base);
}

// The sound engine's update for a streamed voice (0x2E793D, cdecl on the voice; put at 0x642F74 by 0x2E7C87, run by
// the sound thread, 0x2E8311) reads the voice's bank (0x2E638B: its slot in 0x674F08) without checking it's there.
// Leaving a game unloads the game's banks, and if the sound thread updates one of their voices after that it reads
// address 0x128 and the game crashes (with the dynasty game not yet saved). The game's threads really run at once
// here; on the Xbox's one core the window was tiny. A voice whose bank is gone is stopped instead, the way the
// function stops a voice it can't find (0x2E7990: 0x2E5591 on the voice, then 0).
X86_EXTERN_FUNC(__imp__sub_002E793D);
X86_FUNC(sub_002E793D) {
    uint32_t voice = kernel::R32(ctx.esp + 4), id = kernel::R32(voice + 8);
    uint32_t rec = (id & 0x7F) * 96 + kernel::R32(0x674FA8);  // (0x2E75CA, the voice's record)
    if (kernel::R32(rec + 8) == id && *static_cast<uint8_t*>(kernel::HostPtr(rec + 0x14)) == 1) {
        int32_t slot = int32_t(kernel::R32(rec + 0x18));
        int32_t banks = *static_cast<uint8_t*>(kernel::HostPtr(0x674FFE));
        if (slot < 0 || slot >= banks || !kernel::R32(0x674F08 + 4 * uint32_t(slot))) {
            LOG_FIRST(4, "sound: a voice's bank (%d) was unloaded while it played (leaving a game): stopped", slot);
            kernel::CallGuest(ctx, 0x2E5591, {voice});
            kernel::Return(ctx, 0, 0);
            return;
        }
    }
    __imp__sub_002E793D(ctx, base);
}

// The GameCube view (gamecube_camera). The game camera's projection is set by 0x2858C0 (thiscall on the camera):
// the field of view (45, or the camera's own from 0x183050, times 0x188B20's widescreen factor), the vertical scale
// (0x285850), near and far, passed to the engine's projection (0x2F7B90). The GameCube version's same function
// (0x8031E878 in its mvp.elf) multiplies that field of view by 0.9 (0x805EA7B8), or 1.0 when the camera's scene
// (+0x1C) is of kind 1, the Create a Player screen's (scene+0x6F4 there, +0x6F0 here; only that screen makes one,
// 0x804ED290): the field 10% closer, the overlays the same size. The call
// from the game camera (returning to 0x285918) gets the same 0.9; the engine's re-apply of a view's stored
// projection (0x2C20E2, 0x2F839C) and the picture-in-picture views keep what they're given.
static bool CreateAPlayerCamera(uint32_t camera) {  // (esi in 0x2858C0)
    uint32_t scene = camera ? kernel::R32(camera + 0x1C) : 0;
    return scene && kernel::R32(scene + 0x6F0) == 1;
}

X86_EXTERN_FUNC(__imp__sub_002F7B90);
X86_FUNC(sub_002F7B90) {
    if (tools::g_gamecube_camera && kernel::R32(ctx.esp) == 0x285918 && !CreateAPlayerCamera(ctx.esi)) {
        float fov;
        uint32_t bits = kernel::R32(ctx.esp + 4);
        std::memcpy(&fov, &bits, 4);
        if (fov > 1.0f && fov < 170.0f) {
            float gc = fov * 0.9f;
            LOG_FIRST(2, "graphics: the GameCube view: the camera's field of view %.2f -> %.2f degrees", fov, gc);
            std::memcpy(&bits, &gc, 4);
            kernel::W32(ctx.esp + 4, bits);
        }
    }
    __imp__sub_002F7B90(ctx, base);
}

X86_EXTERN_FUNC(__imp__sub_0019E890);
X86_FUNC(sub_0019E890) {
    uint32_t obj = ctx.ecx, which = kernel::R32(ctx.esp + 4), value = kernel::R32(ctx.esp + 8);
    __imp__sub_0019E890(ctx, base);
    if (value != 0x3F4CCCCDu || which > 4) return;  // (0.8)
    if (obj != g_defaulted_obj) {
        g_defaulted_obj = obj;
        g_defaulted_mask = 0;
    }
    g_defaulted_mask |= 1u << which;
}

// Things the Tools menu asks the game to do, run by the game's thread at the end of a frame: the two functions
// that hand a finished frame to D3D (0x2F9320 and 0x2F8D00, around D3DDevice_Swap).
namespace {
void RunToolRequests(X86Context& ctx) {
    ApplySavedOptions(ctx);
    // Happiness numbers (Dynasty Adjustments): EA's debug lines on the Current Contract screen (the byte at 0x65829E,
    // a debug menu's check box, read at 0x23E7BF: each part of the player's happiness, the total, his star level and
    // rating), and EA's HappyTrack started (0x49D4F0: room for 1000 days at 0x65869C) so the game records your club's
    // chemistry each day through 0x49D640, which is logged below
    if (tools::g_happiness_debug) {
        kernel::G<uint8_t>(0x65829E) = 1;
        if (!kernel::R32(0x65869C)) kernel::CallGuest(ctx, 0x49D4F0, {});
    }
    // the Launcher's Unlock everything: done for a profile when it signs in (checked once a second, from 20 seconds
    // after the start, by the same call as the Tools menu's button below)
    static uint32_t frames = 0, unlocked_for = 0xFFFFFFFFu;
    if (tools::g_unlock_all && ++frames >= 1200 && frames % 60 == 0 && tools::g_unlock_request.load() != 1) {
        uint32_t profiles = kernel::R32(0x657288), saved_ecx = ctx.ecx;
        ctx.ecx = profiles;
        uint32_t who = profiles ? kernel::CallGuest(ctx, 0x311650, {}) : 0xFFFFFFFFu;
        ctx.ecx = saved_ecx;
        if (who != unlocked_for) {
            unlocked_for = who;
            if (who != 0xFFFFFFFFu) {
                kernel::CallGuest(ctx, 0x204600, {});
                LOGR("extras: unlocked everything for profile %u (the Launcher's Unlock everything)", who);
            }
        }
    }
    if (tools::g_unlock_request.load() == 1) {
        // EA's "Unlock All Unlockables" (debug menu button, 0x204600): every unlockable for the profile signed in
        // (0x311650 on the profile manager at 0x657288; -1 when there's none)
        uint32_t profiles = kernel::R32(0x657288), saved_ecx = ctx.ecx;
        ctx.ecx = profiles;
        uint32_t who = profiles ? kernel::CallGuest(ctx, 0x311650, {}) : 0xFFFFFFFFu;
        ctx.ecx = saved_ecx;
        if (who == 0xFFFFFFFFu) {
            tools::g_unlock_request = 3;
        } else {
            kernel::CallGuest(ctx, 0x204600, {});
            tools::g_unlock_request = 2;
            LOGR("extras: unlocked everything for profile %u", who);
        }
    }
    if (tools::g_points_request.load() == 1) {
        // EA's "Add Points" (debug menu button, 0x4C9D80): 0x1AD690 (thiscall on the profile manager: profile,
        // points) adds MVP points to the profile (capped by the game)
        uint32_t profiles = kernel::R32(0x657288), saved_ecx = ctx.ecx;
        ctx.ecx = profiles;
        uint32_t who = profiles ? kernel::CallGuest(ctx, 0x311650, {}) : 0xFFFFFFFFu;
        if (who == 0xFFFFFFFFu) {
            tools::g_points_request = 3;
        } else {
            ctx.ecx = profiles;
            kernel::CallGuest(ctx, 0x1AD690, {who, tools::g_points_amount.load()});
            tools::g_points_request = 2;
            LOGR("extras: added %u MVP points to profile %u", tools::g_points_amount.load(), who);
        }
        ctx.ecx = saved_ecx;
    }
    // The payroll budget is the team's org_budget (field 21 of org.dat's table), in the game's $100,000 steps: set to
    // 110% of the payroll when a dynasty starts (0x471670) and moved each off-season by how the team did (0x49C0C0).
    // Read and set through the game's accessors on the database (0x657288): 0x1ADF50 (0) is the dynasty's own
    // team, 0x1ACCB0 (field, team) reads, 0x1ACCE0 (field, team, value) sets; a step is [db+0x204] dollars on top
    // of [db+0x1F4] (0x1AC6E0). Kept up to date only while the Tools menu is open with a dynasty loaded.
    if (tools::Open() && kernel::R32(0x658250) && kernel::R32(0x657288)) {
        uint32_t db = kernel::R32(0x657288), saved_ecx = ctx.ecx, saved_eax = ctx.eax;
        auto f = [](uint32_t va) { uint32_t u = kernel::R32(va); float x; std::memcpy(&x, &u, 4); return x; };
        float step = f(db + 0x204), add = f(db + 0x1F4);
        // the dynasty's own team: what 0x1ADF50 (0) returns, read here, not by calling it. Its list of the user's
        // teams ([db+8]: a count, then 32-byte entries, the team at +0x1C) is empty until a dynasty is loaded, and
        // then 0x1ADF50 reads from address 0 on purpose: the crash on opening the Tools menu outside a dynasty.
        uint32_t users = kernel::R32(db + 8), team = 0xFFFFFFFFu;
        if (InHeap(users, 0x24) && kernel::R32(users) >= 1 && kernel::R32(users) <= 64) team = kernel::R32(users + 4 + 0x1C);
        // (the team is its key, a 32-bit id the accessors look up in org.dat's table, at [db+0x44]; an earlier
        // check took it for a small index, so the budget never showed)
        if (step > 0 && team != 0 && team != 0xFFFFFFFFu && InHeap(kernel::R32(db + 0x44), 0x28)) {
            if (tools::g_budget_request.load() == 1) {
                int steps = std::clamp(int((tools::g_budget_want.load() - add) / step + 0.5f), 0, 0x7FFF);
                ctx.ecx = db;
                kernel::CallGuest(ctx, 0x1ACCE0, {0x15, team, uint32_t(steps)});
                LOGR("dynasty: team %08X's payroll budget set to $%.1f million", team, (steps * step + add) / 1e6f);
            }
            ctx.ecx = db;
            uint32_t steps = kernel::CallGuest(ctx, 0x1ACCB0, {0x15, team});
            tools::g_budget_now = steps < 0x100000 ? float(steps) * step + add : -1.0f;
            // The front office's grade (FORMAT_NOTES "Front-office rating"): 0x49B870 (cdecl, no arguments) works out
            // the user's 0-10 (F to A+) as the game does for its warnings, firing and next spring's budget; a
            // dynasty's (game mode 12, [[db+4]+0x228]) only. Next spring's budget change at that grade is 0x49C0C0's
            // table (0x5AEF40, $100K steps, 11 grades a payroll tier; the tier 0x1ACE20 (0x36, the big-league club,
            // org field 0)). Worked out twice a second while the Tools menu is open.
            static uint32_t fo_frames = 0;
            uint32_t opts = kernel::R32(db + 4);
            if (InHeap(opts, 0x22C) && kernel::R32(opts + 0x228) == 12) {
                if (fo_frames++ % 30 == 0) {
                    int grade = int(kernel::CallGuest(ctx, 0x49B870, {}));
                    ctx.ecx = db;
                    uint32_t club = kernel::CallGuest(ctx, 0x1ACCB0, {0, team});
                    ctx.ecx = db;
                    uint32_t tier = club ? kernel::CallGuest(ctx, 0x1ACE20, {0x36, club}) : 99;
                    if (grade >= 0 && grade <= 10 && tier <= 5) {
                        int change = grade ? int32_t(kernel::R32(0x5AEF40 + 4 * (tier * 11 + uint32_t(grade)))) : 0;
                        tools::g_fo_grade = grade;
                        tools::g_fo_budget_change = float(change) * step;
                        LOG_FIRST(1, "dynasty: front office grade %d (payroll tier %u), next spring's budget %+d steps",
                                  grade, tier + 1, change);
                    } else {
                        tools::g_fo_grade = -1;
                    }
                }
            } else {
                tools::g_fo_grade = -1;
            }
        } else {
            tools::g_budget_now = -1.0f;
        }
        tools::g_budget_request = 0;
        ctx.ecx = saved_ecx;
        ctx.eax = saved_eax;
    } else if (!tools::Open()) {
        tools::g_budget_request = 0;
    }
    if (tools::g_debug_menu_request.load() == 1) {
        // EA's debug menu is built in the released game (root 0x26D280: Restart, Quit, Debug_Hit, Camera,
        // ScriptMenu, Scenario, Replay, RealReplay, Debug_FielderAI, Teleport_Fielder, Fielding, Player_Render,
        // Stadium Render, Render, Create-A-Venue, Misc, Mudlark, Batting, Tuning, Debug_Audio, Controllers) and so
        // is its controller (0x2BD600, kept at 0x65A714; the front end makes its own, 0x232FE4). What's off is the
        // controller's reading of the pads: its update (0x2BD760) only polls them (0x2A3050) while the byte at
        // 0x63D068 is 1, and the constructor clears that when the debug flag 0x65A720 (never set in this build) is
        // 0. Event 11 to its handler (0x2AF310, thiscall on controller + 0x24) shows or hides the menu and pauses
        // the game as it does; with the byte set, the pads then work it.
        uint32_t controller = kernel::R32(0x65A714);
        if (!controller) {
            tools::g_debug_menu_request = 3;
        } else {
            uint32_t saved_ecx = ctx.ecx;
            *static_cast<uint8_t*>(kernel::HostPtr(0x63D068)) = 1;
            ctx.ecx = controller + 0x24;
            kernel::CallGuest(ctx, 0x2AF310, {11});
            ctx.ecx = saved_ecx;
            tools::g_debug_menu_request = 2;
            bool shown = (kernel::R32(0x663AB0) & 0xFF) != 0;
            // (hidden: the pads let go of it too, so nothing moves through a menu that can't be seen)
            *static_cast<uint8_t*>(kernel::HostPtr(0x63D068)) = shown ? 1 : 0;
            LOGR("extras: EA's debug menu %s", shown ? "shown" : "hidden");
        }
    }
}
}  // namespace
X86_EXTERN_FUNC(__imp__sub_002F9320);
X86_FUNC(sub_002F9320) {
    __imp__sub_002F9320(ctx, base);
    RunToolRequests(ctx);
}
X86_EXTERN_FUNC(__imp__sub_002F8D00);
X86_FUNC(sub_002F8D00) {
    __imp__sub_002F8D00(ctx, base);
    RunToolRequests(ctx);
}

// Player progression (FORMAT_NOTES "Player progression"): once a year when spring training ends, 0x48F340 runs
// 0x486200(player, staff modifiers, playing-time penalty) for every player. Only the user's organization is given
// staff modifiers and a penalty; the CPU clubs and free agents get none (no modifiers, 0). In a dynasty, which has no
// coaches, the user's hitters come out with a staff penalty, and every one of them gets the full playing-time
// penalty because this season's tables are still empty then. Three Dynasty Adjustments, all off by default:
// - prog_equal: in a dynasty (not owner mode, which has real staff), the user's organization is given what the CPU
//   clubs are given.
// - prog_playing_time: every club's players are given a penalty from last season's big-league numbers: the game's
//   -20 for a player who barely played, fading to none at 200 plate appearances or 50 innings (scaled to the season's
//   length). A player with no big-league numbers last season gets none (he was in the minors, or hurt).
// - prog_fix_slips: the new rating is min + range x percent, truncated, computed in float; for some values (5, 10,
//   20 ... of 0-100; 3, 6, 12, 13 of 0-15) it comes out just under the whole number and loses a point even when the
//   roll means no change. A thousandth is added before the truncation (0x1D2EF0, 0x1D2FA0, 0x1D3050). A fastball's
//   velocity slips every time: its range goes to 101, which the percent is of, and the new one is made with the most
//   held to 100, so 95 meant to hold comes out 94.06 and a fastball loses a mile an hour. It's put back on its range.
//   0x1D38E0 then answers with the change (the new rating less the old percent), which the slower pitches are moved
//   against (0x44A420): the change in the rating itself is given.
namespace {
bool OwnerMode(X86Context& ctx) {
    return (kernel::CallGuest(ctx, 0x20DF10, {}) & 0xFF) != 0;  // the owner-mode test (game mode 13), as its staff pay uses
}
int LastSeasonPenalty(X86Context& ctx, uint32_t player, uint32_t& used, bool& pitcher) {
    uint32_t db = kernel::R32(0x657288), saved_ecx = ctx.ecx;
    ctx.ecx = db;
    pitcher = (kernel::CallGuest(ctx, 0x1B8150, {player}) & 0xFF) != 0;
    double games = std::clamp<double>(SeasonGames(), 12, 162), have, need;
    if (pitcher) {
        uint32_t g = kernel::CallGuest(ctx, 0x1CA0D0, {0u, player, 0u});
        uint32_t ip = kernel::CallGuest(ctx, 0x1CA0D0, {1u, player, 0u});
        uint32_t thirds = kernel::CallGuest(ctx, 0x1CA0D0, {2u, player, 0u});
        used = g ? ip : 0;
        have = g ? ip + thirds / 3.0 : 0;
        need = 50 * games / 162;
    } else {
        used = kernel::CallGuest(ctx, 0x1C9A00, {11u, player, 0u, 2u});  // plate appearances
        have = used;
        need = 200 * games / 162;
    }
    ctx.ecx = saved_ecx;
    if (have <= 0 || have >= need) return 0;
    return -int(std::lround(20 * (1 - have / need)));
}
}  // namespace
X86_EXTERN_FUNC(__imp__sub_00486200);
X86_FUNC(sub_00486200) {
    uint32_t player = kernel::R32(ctx.esp + 4), staff = kernel::R32(ctx.esp + 8);
    int pt = int(kernel::R32(ctx.esp + 12));
    bool user = staff != 0;  // (the CPU clubs and free agents are given no modifiers)
    if (user) {
        static std::atomic<int> shown{0};
        if (shown.fetch_add(1) < 1) {
            std::string m;
            for (int i = 0; i < 14; i++) m += " " + std::to_string(int32_t(kernel::R32(staff + 4 * i)));
            LOGR("progression: your organization's staff modifiers:%s (playing-time penalty %d)", m.c_str(), pt);
        }
    }
    if (tools::g_prog_equal && user && !OwnerMode(ctx)) {
        kernel::W32(ctx.esp + 8, 0);
        pt = 0;
        LOG_FIRST(1, "progression: your organization develops by the CPU clubs' rules");
    }
    if (tools::g_prog_playing_time) {
        uint32_t used = 0;
        bool pitcher = false;
        pt = LastSeasonPenalty(ctx, player, used, pitcher);
        static std::atomic<int> logged{0};
        if (pt && logged.fetch_add(1) < 5)
            LOGR("progression: %08X had %u %s last season: playing-time penalty %d", player, used,
                 pitcher ? "innings" : "plate appearances", pt);
    }
    kernel::W32(ctx.esp + 12, uint32_t(pt));
    __imp__sub_00486200(ctx, base);
}
// - top_ratings: only that percent of a gain above 85 percent of a rating's range counts (above the rating he had, when
//   it was higher already), the rest of a point settled by chance; a fastball's velocity (pitching field 5) above 95
//   mph, the other pitches' velocities (10, 15, 20, 25) not at all: the game keeps those within their types' speeds.
//   Ratings already there aren't lowered, and losses are the game's. The three functions are thiscall (stack: the
//   attribute table, the field, the rating as a percent of its range as a float, ...) and leave the new rating in st0;
//   each table has its own max and min, asked of the attribute table by the field.
namespace {
struct Rating {
    double old = 0, top = 0;  // the rating he had, and where a gain starts to count less (0: it always counts)
    double lo = 0, scale = 1;  // the range's least, and the range over the one the game writes with (velocity: 1.01)
};
thread_local double g_rating_change = 0;  // the last pitching rating's, with prog_fix_slips
Rating RatingBefore(X86Context& ctx, uint32_t max_fn, uint32_t min_fn, bool pitching) {
    Rating r;
    if (tools::g_top_ratings >= 100 && !tools::g_prog_fix_slips) return r;
    uint32_t table = kernel::R32(ctx.esp + 4), field = kernel::R32(ctx.esp + 8), bits = kernel::R32(ctx.esp + 12);
    bool velocity = pitching && field >= 5 && field % 5 == 0;
    float pct;
    std::memcpy(&pct, &bits, 4);
    uint32_t eax = ctx.eax, ecx = ctx.ecx, edx = ctx.edx;
    ctx.ecx = table;
    const double most = int32_t(kernel::CallGuest(ctx, max_fn, {field})), hi = std::min(most, 100.0);
    ctx.ecx = table;
    double lo = int32_t(kernel::CallGuest(ctx, min_fn, {field}));
    ctx.eax = eax, ctx.ecx = ecx, ctx.edx = edx;
    if (hi <= lo) return r;
    r.old = std::round(lo + (most - lo) * pct / 100);
    r.lo = lo;
    r.scale = (most - lo) / (hi - lo);
    if (tools::g_top_ratings < 100 && (!velocity || field == 5)) r.top = velocity ? 95 : lo + (hi - lo) * 0.85;
    return r;
}
double RatingAfter(const Rating& r, double now) {
    double from = std::max(r.old, std::floor(r.top)), gain = std::floor(now + 0.001) - from;
    if (r.top <= 0 || gain <= 0) return now;
    static std::mt19937 rng{std::random_device{}()};
    double kept = std::floor(gain * tools::g_top_ratings / 100.0 + std::uniform_real_distribution<double>(0, 1)(rng));
    LOG_FIRST(5, "progression: a gain from %.0f to %.0f held to %.0f (top_ratings %u)", r.old, std::floor(now + 0.001),
              from + kept, tools::g_top_ratings);
    return from + kept + 0.001;  // (the caller truncates it)
}
}  // namespace
#define PROGRESSION_RATING(addr, max_fn, min_fn, pitching)                 \
    X86_EXTERN_FUNC(__imp__sub_##addr);                                    \
    X86_FUNC(sub_##addr) {                                                 \
        Rating before = RatingBefore(ctx, max_fn, min_fn, pitching);       \
        __imp__sub_##addr(ctx, base);                                      \
        double& now = ctx.st[ctx.top & 7];                                 \
        if (tools::g_prog_fix_slips) now = std::min(before.lo + (now - before.lo) * before.scale, 100.0) + 0.001; \
        if (before.top > 0) now = RatingAfter(before, now);                \
        g_rating_change = std::floor(now) - before.old;                    \
    }
PROGRESSION_RATING(001D2EF0, 0x1AC830, 0x1AC860, false)
PROGRESSION_RATING(001D2FA0, 0x1AC850, 0x1AC880, false)
PROGRESSION_RATING(001D3050, 0x1AC840, 0x1AC870, true)
#undef PROGRESSION_RATING
X86_EXTERN_FUNC(__imp__sub_001D38E0);
X86_FUNC(sub_001D38E0) {
    __imp__sub_001D38E0(ctx, base);
    if (tools::g_prog_fix_slips) ctx.eax = uint32_t(int32_t(g_rating_change));
}

// CPU budgets each spring (FORMAT_NOTES "Front-office rating"): 0x49C0C0 sets an organization's budget for the
// new season. The user's moves by his grade; every CPU club's goes up by the global at 0x636004 (60, in $100K steps:
// $6M a year, without end). cpu_budget_growth is put there for the call and the game's value put back after it.
X86_EXTERN_FUNC(__imp__sub_0049C0C0);
X86_FUNC(sub_0049C0C0) {
    uint32_t step = tools::g_cpu_budget_growth;
    if (step >= 60 || !kernel::R32(0x657288)) {
        __imp__sub_0049C0C0(ctx, base);
        return;
    }
    uint32_t game_value = kernel::R32(0x636004);
    kernel::W32(0x636004, step);
    LOG_FIRST(1, "budgets: CPU clubs' budgets up %u ($100K steps) this spring, not %u", step, game_value);
    __imp__sub_0049C0C0(ctx, base);
    kernel::W32(0x636004, game_value);
}

// Simulated games (FORMAT_NOTES "How ratings and sliders meet in play"): a game whose two sides no controller plays
// (the game object's +0x588 and +0x58C both -1), as every simulated dynasty game is. Contact (0x8DF70) and power
// (0x8DE00) are thiscall on a player's ratings, whose +0xA4 is the player and his +0x3E4 the game; the difficulty
// (0x86F40) is thiscall on the player.
// - sim_cpu_bonus_off: the CPU's difficulty bonus to contact and power (All-Star +0.05, MVP +0.10 on the slider: x1.02
//   and x1.04 at 50) is skipped there, by answering Pro (1, no bonus) to those two calls alone. The difficulty's other
//   uses (fielders' effort and so on) keep the game's answer, so both sides stay at the same level.
// - sim_hitting: contact and power there are made sim_hitting percent of themselves.
namespace {
bool Readable(uint32_t va, uint32_t n) {  // the heap, or the game's image and its data (up to 0x700000)
    return InHeap(va, n) || (va >= 0x10000 && va < 0x700000 && n < 0x700000 - va);
}
bool NobodyPlays(uint32_t player) {
    if (!Readable(player, 0x3E8)) return false;
    uint32_t game = kernel::R32(player + 0x3E4);
    if (!Readable(game, 0x590)) return false;
    return kernel::R32(game + 0x588) == 0xFFFFFFFFu && kernel::R32(game + 0x58C) == 0xFFFFFFFFu;
}
void SimHitting(X86Context& ctx, uint32_t ratings, const char* what) {
    uint32_t pct = tools::g_sim_hitting;
    if (pct == 100 || pct < 50 || pct > 150 || !Readable(ratings, 0xA8)) return;
    if (!NobodyPlays(kernel::R32(ratings + 0xA4))) return;
    ctx.st[ctx.top & 7] = ctx.st[ctx.top & 7] * pct / 100.0;
    LOG_FIRST(2, "sim games: %s made %u%%", what, pct);
}
}  // namespace
X86_EXTERN_FUNC(__imp__sub_00086F40);
X86_FUNC(sub_00086F40) {
    uint32_t ret = kernel::R32(ctx.esp), player = ctx.ecx;
    __imp__sub_00086F40(ctx, base);
    if (tools::g_sim_cpu_bonus_off && (ret == 0x8E004 || ret == 0x8DE94) && ctx.eax > 1 && NobodyPlays(player)) {
        LOG_FIRST(2, "sim games: the CPU's difficulty bonus (difficulty %u) left out of %s", ctx.eax,
                  ret == 0x8E004 ? "contact" : "power");
        ctx.eax = 1;
    }
}
X86_EXTERN_FUNC(__imp__sub_0008DF70);
X86_FUNC(sub_0008DF70) {
    uint32_t ratings = ctx.ecx;
    __imp__sub_0008DF70(ctx, base);
    SimHitting(ctx, ratings, "contact");
}
X86_EXTERN_FUNC(__imp__sub_0008DE00);
X86_FUNC(sub_0008DE00) {
    uint32_t ratings = ctx.ecx;
    __imp__sub_0008DE00(ctx, base);
    SimHitting(ctx, ratings, "power");
}

// CPU resting (FORMAT_NOTES "Energy"). Before each dynasty game but spring training's, 0x1D04A0 rests up to two of
// a CPU club's tired regulars (the user's clubs are left to the user): 0x1A72D0 (thiscall on the in-game team:
// chances[10], level) gives each lineup position (+0x174, slots; the pitcher's none) a chance from the table at
// 0x635D00 by his energy's tens and a column, and the highest is rolled until two have sat or none is left. The level
// is 0x1BDC90's 0 (the first 60% of the season), 1 (to 85%) or 2 (after, and the playoffs), but the column is worked
// out as (level - 1) / 2, so it's always 0, the early season's: the table's columns 1-4 (resting less and less) are
// never used. cpu_rest: 0 as the game; 1 the column is the level (less rest late in the season, least in the
// playoffs, as the table was laid out); 2 more (each player's chance one energy step lower: a 60s player sits 40% of
// the time, not 20%); 3 never. Energy is read as Tired below reads it (energy_tired), so a higher mark rests sooner.
X86_EXTERN_FUNC(__imp__sub_001A72D0);
X86_FUNC(sub_001A72D0) {
    uint32_t team = ctx.ecx, chances = kernel::R32(ctx.esp + 4), level = kernel::R32(ctx.esp + 8);
    __imp__sub_001A72D0(ctx, base);
    uint32_t mode = tools::g_cpu_rest, tired = tools::g_energy_tired;
    if ((mode == 0 && (tired == 60 || tired < 10 || tired > 100)) || mode > 3 || !Readable(team, 0xC90) ||
        !Readable(chances, 40))
        return;
    uint32_t table = team + 0xC8C, vt = kernel::R32(table);
    if (!Readable(vt, 0x14)) return;
    uint32_t get = kernel::R32(vt + 0x10), saved_ecx = ctx.ecx, saved_eax = ctx.eax;
    uint32_t column = mode == 1 ? std::min<uint32_t>(level, 4) : 0;
    for (uint32_t i = 1; i < 10; i++) {
        uint8_t slot = kernel::G<uint8_t>(team + 0x174 + i);
        if (slot == 0xFF) continue;
        int chance = 0;
        if (mode != 3) {
            ctx.ecx = table;
            int energy = int(kernel::CallGuest(ctx, get, {0x1D, uint32_t(slot)}));
            if (tired >= 10 && tired <= 100) energy = int(std::lround(energy * 60.0 / tired));
            int step = std::clamp(energy / 10, 0, 9);
            if (mode == 2) step = std::max(step - 1, 0);
            chance = int(kernel::R32(0x635D00 + 4 * (uint32_t(step) * 5 + column)));
        }
        kernel::W32(chances + 4 * i, uint32_t(chance));
    }
    ctx.ecx = saved_ecx;
    ctx.eax = saved_eax;
    LOG_FIRST(3, "resting: club's rest chances made by cpu_rest %u (level %u, column %u)", mode, level, column);
}

// The winter's rookies (0x4842F0, stdcall: 1 retired players' places only, 1 star levels drawn). Each takes a retired
// player's place, and the winter's one call (0x49CA06) has him take that player's star level too; with rookie_quality
// on, it's drawn from rookie.big's star.csv instead (dynasty_data.cpp writes the shares), as the game does itself for a
// dynasty started with its retirements. His position stays the retired player's.
X86_EXTERN_FUNC(__imp__sub_004842F0);

// The draft class from MVP 06 (src/common/draft_class.h). Once the winter's rookies are made, and before anyone has been
// drafted, players of the dynasty's class file take their places: the game's own getters and setters read and write them
// (all thiscall on the database [0x657288], the field's number first, then the player's key). The class is the list at
// +4 of 0x4842F0's object: keys at +8, how many at +0xC; the game sorts it by value once it's made (0x45A7F0, 1), and
// so it's sorted again here.
namespace {
struct Database {
    X86Context& ctx;
    uint32_t db = kernel::R32(0x657288);
    uint32_t Call(uint32_t fn, std::initializer_list<uint32_t> args) {
        ctx.ecx = db;
        return kernel::CallGuest(ctx, fn, args);
    }
    int Get(uint32_t field, uint32_t key) { return int(Call(0x1AC890, {field, key})); }
    void Set(uint32_t field, uint32_t key, int v) { Call(0x1AC970, {field, key, uint32_t(v)}); }
    int Bat(uint32_t field, uint32_t key, uint32_t hand) { return int(Call(0x1ACA50, {field, key, hand})); }
    void SetBat(uint32_t field, uint32_t key, uint32_t hand, int v) { Call(0x1ACA80, {field, key, hand, uint32_t(v)}); }
    int Pit(uint32_t field, uint32_t key) { return int(Call(0x1ACAB0, {field, key})); }
    void SetPit(uint32_t field, uint32_t key, int v) { Call(0x1ACB10, {field, key, uint32_t(v)}); }
    std::string Text(uint32_t field, uint32_t key, uint32_t buffer) {
        kernel::W32(buffer, 0);
        Call(0x1AC8C0, {field, key, buffer});
        const char* t = reinterpret_cast<const char*>(kernel::HostPtr(buffer));
        return std::string(t, strnlen(t, 16));
    }
    void SetText(uint32_t field, uint32_t key, const std::string& s, uint32_t buffer) {
        std::memcpy(kernel::HostPtr(buffer), s.c_str(), s.size() + 1);
        Call(0x1AC9A0, {field, key, buffer});
    }
};
// playerattrib fields (the pitches: 6 to 10 the second's type, movement, way, control and velocity, 5 more each time)
enum : uint32_t {
    kAudio = 0x00, kBorn = 0x01, kHeight = 0x02, kWeight = 0x03, kNumber = 0x04, kPosition = 0x05, kSecond = 0x06,
    kBats = 0x08, kThrows = 0x09, kStar = 0x16, kStance = 0x21, kHair = 0x23, kSkin = 0x24, kHairColour = 0x25,
    kFacialHair = 0x28, kFace = 0x2C,
    kStamina = 0, kPickoff = 1, kControl = 4, kVelocity = 5, kPitch2 = 6, kDelivery = 26, kStaminaLeft = 27,
    kSpray = 20,
};

// MVP 06's deliveries and stances for a winter's made-up rookies (rookie_06: how many in 100 get each; the mod "MVP 06
// Content" on). The game's own maker (0x472510) gives every hitter stance 0-3 at random (0x4732DD) and every pitcher
// delivery 0-3 (0x473BB2), 1 mostly. A stance is one of the nine of 06's nearest the one he was given; a delivery is
// picked by how many pitchers throw that way, since the game's four say nothing about it, but a knuckleballer's is 06's.
void Rookies06(X86Context& ctx, uint32_t object) {
    const int chance = int(std::min<uint32_t>(tools::g_rookie_06, 100));
    if (!chance) return;
    const bool deliveries = Has06Deliveries(), stances = Has06Stances();
    if (!deliveries && !stances) {
        LOGW("rookies: MVP 06 Content isn't on, so none get its deliveries or stances");
        return;
    }
    const uint32_t keys = kernel::R32(object + 8), count = kernel::R32(object + 0xC);
    if (!count || count > 3250) return;
    static constexpr int kOverhand[] = {0, 1, 2, 7, 8, 9, 17, 18, 19}, kThreeQuarter[] = {3, 4, 5, 10, 11, 12, 20, 21, 22},
                         kSidearm[] = {6, 13, 14, 15, 23, 24}, kSubmarine[] = {16, 25};
    static constexpr int kStances[4] = {0, 9, 27, 18};  // (the game's generic, bent, crouched, upright: 06's nine nearest each)
    std::mt19937 rng{std::random_device{}()};
    auto under = [&](int n) { return int(std::uniform_int_distribution<int>(0, n - 1)(rng)); };
    const uint32_t saved_esp = ctx.esp;
    ctx.esp -= 0x80;
    Database db{ctx};
    std::set<uint32_t> made;
    int threw = 0, stood = 0;
    for (uint32_t i = 0; i < count; i++) {
        const uint32_t k = kernel::R32(keys + 4 * i);
        if (!made.insert(k).second) continue;
        if (stances && under(100) < chance) {
            const int own = db.Get(kStance, k);
            db.Set(kStance, k, 66 + (own >= 0 && own < 4 ? kStances[own] + under(9) : under(36)));
            stood++;
        }
        if (!deliveries || !draftclass::Pitches(db.Get(kPosition, k)) || under(100) >= chance) continue;
        bool knuckleball = false;
        for (uint32_t p = 0; p < 4; p++) knuckleball |= db.Pit(kPitch2 + 5 * p, k) == 3;
        const int way = under(100);
        db.SetPit(kDelivery, k, 59 + (knuckleball ? 26 : way < 45 ? kThreeQuarter[under(9)] : way < 87 ? kOverhand[under(9)]
                                      : way < 97 ? kSidearm[under(6)] : kSubmarine[under(2)]));
        threw++;
    }
    ctx.esp = saved_esp;
    LOGI("rookies: of %zu, %d with one of MVP 06's stances and %d with one of its deliveries (rookie_06 %d)", made.size(),
         stood, threw, chance);
}

void DraftClassIn(X86Context& ctx, uint32_t object) {
    std::string dynasty = draftclass::CurrentDynasty();
    std::string text = draftclass::Load(dynasty, false);
    if (text.empty()) return;
    auto cls = draftclass::Read(text);
    uint32_t keys = kernel::R32(object + 8), count = kernel::R32(object + 0xC);
    if (cls.empty() || !count || count > 3250) {
        LOGW("draft class: %zu players in the file, %u rookies: left alone", cls.size(), count);
        return;
    }
    uint32_t saved_esp = ctx.esp;
    ctx.esp -= 0x80;  // (a buffer for names below the caller's stack)
    uint32_t buffer = ctx.esp + 0x20;
    Database db{ctx};
    int today = int(db.Call(0x1AE100, {0, 0}));  // days, 1 the first of January 1948
    using namespace std::chrono;
    int winter = int(year_month_day(sys_days(year(1948) / 1 / 1) + days(today - 1)).year());

    std::vector<draftclass::Rookie> rookies;
    std::set<uint32_t> made;
    for (uint32_t i = 0; i < count; i++) {
        draftclass::Rookie r;
        uint32_t k = r.key = kernel::R32(keys + 4 * i);
        if (!made.insert(k).second) continue;
        r.position = db.Get(kPosition, k), r.star = db.Get(kStar, k);
        r.age = (today - db.Get(kBorn, k)) / 365.25;
        for (size_t f = 0; f < draftclass::kRatings; f++) r.ratings[f] = db.Get(draftclass::kRatingField[f], k);
        for (uint32_t h = 0; h < 2; h++)
            for (uint32_t f = 0; f < 2; f++) r.hitting[2 * h + f] = db.Bat(f, k, h);
        r.looks = {db.Get(kSkin, k), db.Get(kFace, k), db.Get(kHair, k), db.Get(kHairColour, k), db.Get(kFacialHair, k)};
        if (draftclass::Pitches(r.position)) {
            r.pitching.stamina = db.Pit(kStamina, k), r.pitching.pickoff = db.Pit(kPickoff, k);
            r.pitching.control = db.Pit(kControl, k), r.pitching.velocity = db.Pit(kVelocity, k);
            for (uint32_t p = 0; p < 4; p++) {
                uint32_t f = kPitch2 + 5 * p;
                int type = db.Pit(f, k);
                if (type < 1 || type > 14) continue;
                r.pitching.pitches[p] = {type, db.Pit(f + 1, k), db.Pit(f + 3, k), db.Pit(f + 4, k), db.Pit(f + 2, k)};
            }
        }
        rookies.push_back(r);
    }
    // everyone else's name, so nobody comes in under one that's taken (the players' keys: 12 bytes each, at +4 of
    // [db+0x184], how many at +8)
    std::set<std::string> taken;
    uint32_t list = kernel::R32(db.db + 0x184), all = kernel::R32(list + 4), n = kernel::R32(list + 8);
    for (uint32_t i = 0; i < n && n <= 3250; i++) {
        uint32_t k = kernel::R32(all + 12 * i);
        if (!made.count(k)) taken.insert(db.Text(0, k, buffer) + " " + db.Text(1, k, buffer));
    }
    // who came before; this winter's again when it's played again from an older save
    auto used = draftclass::ReadUsed(draftclass::Load(dynasty, true));
    std::erase_if(used, [&](auto& u) { return u.winter >= winter; });
    std::set<std::string> ids;
    for (auto& u : used) ids.insert(u.id);

    std::mt19937 rng{std::random_device{}()};
    auto in = draftclass::Fit(cls, rookies, ids, taken, rng);
    for (auto& d : in) {
        const auto& p = cls[d.prospect];
        uint32_t k = rookies[d.rookie].key;
        db.SetText(0, k, p.first, buffer);
        db.SetText(1, k, p.last, buffer);
        ctx.ecx = kernel::R32(0x6572A0);  // (how the announcer says his last name, as the game's rookie maker asks)
        db.Set(kAudio, k, int(kernel::CallGuest(ctx, 0x1A9040, {buffer})));
        db.Set(kBorn, k, today - int((d.age - 0.5) * 365.25) - int(rng() % 365));
        db.Set(kHeight, k, p.height), db.Set(kWeight, k, p.weight), db.Set(kNumber, k, p.number);
        db.Set(kSecond, k, p.second), db.Set(kBats, k, p.bats), db.Set(kThrows, k, p.throws);
        db.Set(kStance, k, p.stance);
        db.Set(kSkin, k, d.looks.skin), db.Set(kFace, k, d.looks.face), db.Set(kHair, k, d.looks.hair);
        db.Set(kHairColour, k, d.looks.hair_colour), db.Set(kFacialHair, k, d.looks.facial_hair);
        for (size_t f = 0; f < draftclass::kRatings; f++) db.Set(draftclass::kRatingField[f], k, d.ratings[f]);
        for (uint32_t h = 0; h < 2; h++) {
            for (uint32_t f = 0; f < 2; f++) db.SetBat(f, k, h, d.hitting[2 * h + f]);
            for (uint32_t f = 0; f < 3; f++) db.SetBat(kSpray + f, k, h, p.spray[3 * h + f]);
        }
        if (draftclass::Pitches(p.position)) {
            auto& t = d.pitching;
            db.SetPit(kStamina, k, t.stamina), db.SetPit(kStaminaLeft, k, t.stamina);
            db.SetPit(kPickoff, k, t.pickoff), db.SetPit(kControl, k, t.control), db.SetPit(kVelocity, k, t.velocity);
            db.SetPit(kDelivery, k, t.delivery);
            for (uint32_t i = 0; i < 4; i++) {
                uint32_t f = kPitch2 + 5 * i;
                auto& q = t.pitches[i];
                db.SetPit(f, k, q.type), db.SetPit(f + 1, k, q.movement), db.SetPit(f + 2, k, q.way);
                db.SetPit(f + 3, k, q.control), db.SetPit(f + 4, k, q.velocity);
            }
        }
        db.Call(0x460690, {k});  // (what he chases, takes and misses, from his plate discipline: the maker's last step)
        used.push_back({winter, p.id, p.first, p.last, p.college, k, p.year, p.position});
    }
    ctx.ecx = object + 4;
    kernel::CallGuest(ctx, 0x45A7F0, {1});
    ctx.esp = saved_esp;
    if (!draftclass::Save(dynasty, used)) LOGW("draft class: can't write who was used");
    LOGI("draft class: winter %d, %zu of %zu rookies are MVP 06's (%zu in the class, %zu used before)", winter, in.size(),
         rookies.size(), cls.size(), ids.size());
}
}  // namespace

X86_FUNC(sub_004842F0) {
    bool winter = kernel::R32(ctx.esp) == 0x49CA0B;
    uint32_t object = ctx.ecx;
    if (tools::g_rookie_quality >= 1 && tools::g_rookie_quality <= 3 && winter) {
        kernel::W32(ctx.esp + 8, 1);
        LOG_FIRST(3, "rookies: star levels drawn (rookie_quality %u)", tools::g_rookie_quality);
    }
    __imp__sub_004842F0(ctx, base);
    if (winter) Rookies06(ctx, object);
    if (winter) DraftClassIn(ctx, object);  // (its players come with their own)
}

// Rookies' pitches (rookie_pitches; FORMAT_NOTES "Pitch types and movement"). The way each pitch of a made-up pitcher
// breaks is picked by its type in 0x449700 (the type in eax, his throwing hand in ecx, 0 right; called four times, all
// by the rookie maker). It only knows types 1-9: any other (circle change, forkball, knuckle curve, palmball, slurve)
// is given 0, a break straight up. And its two-seam fastballs (8) are the wrong hand's: 5 for a right-hander, 3 for a
// left-hander, where the real pitchers' are 3 and 5. With the setting on, the first are given what most real ones have
// and the second swapped. Pitchers already in a dynasty aren't changed.
X86_EXTERN_FUNC(__imp__sub_00449700);
X86_FUNC(sub_00449700) {
    uint32_t type = ctx.eax;
    bool left = ctx.ecx != 0;
    __imp__sub_00449700(ctx, base);
    if (!tools::g_rookie_pitches) return;
    uint32_t was = ctx.eax;
    if (type == 8) ctx.eax = left ? 5 : 3;
    else if (type == 10 || type == 14) ctx.eax = left ? 2 : 6;
    else if (type >= 11 && type <= 13) ctx.eax = 4;
    if (ctx.eax != was)
        LOG_FIRST(3, "rookies: a %s-hander's pitch of type %u breaks %u, not %u", left ? "left" : "right", type, ctx.eax, was);
}

// The commentary's list of what has happened in the game (35 rows of 0x38 bytes, a row's kind at +4; +0x7B0 the row it's
// at and +0x7B4 the last one, -1 when there are none). 0x155EB0 (thiscall: a kind, a value, a row or -1 to look for it)
// goes back through the rows until it meets the one it's at, and with none in the list it never does: the game stood still
// for good. (Seen in the test build, where the speech files are missing and nothing is ever put in the list, in the
// Scenario Editor's 9th inning. Whether it can be empty in a full install isn't known.) There's nothing to find then.
X86_EXTERN_FUNC(__imp__sub_00155EB0);
X86_FUNC(sub_00155EB0) {
    const uint32_t list = ctx.ecx;
    if (kernel::R32(ctx.esp + 12) == ~0u && kernel::R32(list + 0x7B0) == ~0u && kernel::R32(list + 0x7B4) == ~0u) {
        LOG_FIRST(1, "commentary: nothing to look back on yet (the game would have stood still)");
        ::kernel::Return(ctx, 0, 3);
        return;
    }
    __imp__sub_00155EB0(ctx, base);
}

// Repeated pitches (repeat_pitches; EA's debug text calls it "CPU sees obvious repeat pitch"). After each pitch 0x1BAF50
// (thiscall on the game's list of pitches: +4 the count, +8 the last one's index, +0xF5C the rows of 0x88 bytes, +0x1950
// the flag it sets) looks back over at most 11 pitches of the same pitcher's, and
// counts those of the last one's type (not a knuckleball, 3) and those within 0.4 of its spot (a left-handed hitter's
// turned round). 8 of either set the flag, and the CPU's hitter swings at the next strike with the good timing of
// 0x1DB90. For another number the same is counted here; a row's pitcher is at +0, its hitter at +4, the spot at +8 and
// +12, and in +16 the pitching side (bit 0) and the type (bits 1-4).
X86_EXTERN_FUNC(__imp__sub_001BAF50);
X86_FUNC(sub_001BAF50) {
    const uint32_t list = ctx.ecx, want = std::max<uint32_t>(tools::g_repeat_pitches, 2);
    __imp__sub_001BAF50(ctx, base);
    if (want == 8) return;
    auto byte = [](uint32_t a) { return *(const uint8_t*)kernel::HostPtr(a); };
    auto real = [](uint32_t a) { return std::bit_cast<float>(kernel::R32(a)); };
    const bool was = byte(list + 0x1950) != 0;
    const uint32_t holder = kernel::R32(0x65A690), game = holder ? kernel::R32(holder + 8) : 0;
    if (!kernel::R32(0x659E24) || !game || kernel::R32(game + 0x6F0) != 0) return;
    *(uint8_t*)kernel::HostPtr(list + 0x1950) = 0;
    if (want > 11) return;
    const int count = int(kernel::R32(list + 4)), last = int(kernel::R32(list + 8));
    if (count - 1 >= 0x258 || count < 1 || last < 0) return;
    const uint32_t rows = kernel::R32(list + 0xF5C), side = byte(kernel::R32(kernel::R32(game + 0x6F4) + 0x14) + 0x1C9E) == 0;
    auto call = [&](uint32_t fn, uint32_t self, std::initializer_list<uint32_t> args) { ctx.ecx = self; return kernel::CallGuest(ctx, fn, args); };
    if (call(0xB8F00, game, {side}) == 0xFFFFFFFF) return;  // (nobody plays the pitcher's side)
    auto spot = [&](uint32_t row, float& x, float& y) {
        x = real(row + 8), y = real(row + 12);
        if (uint8_t(call(0x1B0AC0, list, {kernel::R32(row), side, kernel::R32(row + 4)}))) x = -x;
    };
    const uint32_t now = rows + uint32_t(last) * 0x88, pitcher = kernel::R32(now), type = (kernel::R32(now + 16) >> 1) & 15;
    float x0, y0;
    spot(now, x0, y0);
    uint32_t seen = 0, types = 0, spots = 0;
    for (int i = count - 2; i >= 0 && seen <= 10; i--) {
        const uint32_t row = rows + uint32_t(std::min(i, last)) * 0x88, bits = kernel::R32(row + 16);
        if (((~bits) & 1) != side || kernel::R32(row) != pitcher) continue;
        seen++;
        if (type != 3 && ((bits >> 1) & 15) == type) types++;
        float x, y;
        spot(row, x, y);
        if (std::hypot(x0 - x, y0 - y) < 0.4f) spots++;
    }
    const bool flag = types >= want || spots >= want;
    *(uint8_t*)kernel::HostPtr(list + 0x1950) = flag;
    if (flag || was) LOG_FIRST(12, "repeated pitches: %u of %u the same type, %u near the spot (%u wanted): %s", types, seen, spots, want, flag ? "seen" : "not seen");
}

// How many tired regulars a CPU club rests before a game (cpu_rest_max, the game's 2). 0x1D04A0 (thiscall on the
// in-game team, the level as its one argument) fills a chances[10] array (0x1A72D0), then, until its list of
// substitutions (a small vector at [ebp-0x20]: vtable 0x5AE598, data, count, capacity 10, its 10-byte buffer after it)
// holds 2, takes the highest chance left, rolls it (x100, truncated: sat if it's no more than the chance) and puts in a
// bench player through 0x1CC720 (thiscall: position, chances, list), and zeroes that chance. For another limit the
// same is done here, with the arrays on the guest stack and the limit in place of 2.
X86_EXTERN_FUNC(__imp__sub_001D04A0);
X86_FUNC(sub_001D04A0) {
    uint32_t limit = tools::g_cpu_rest_max;
    if (limit == 2 || limit < 1 || limit > 9) {
        __imp__sub_001D04A0(ctx, base);
        return;
    }
    uint32_t team = ctx.ecx, level = kernel::R32(ctx.esp + 4), saved_esp = ctx.esp;
    ctx.esp -= 0x100;  // (room below the caller's stack for the arrays, kept clear of the calls' own pushes)
    uint32_t area = ctx.esp + 0x40, chances = area, list = area + 0x40, buf = area + 0x60;
    for (uint32_t i = 0; i < 0x80; i += 4) kernel::W32(area + i, 0);
    kernel::W32(list, 0x5AE598);
    kernel::W32(list + 4, buf);
    kernel::W32(list + 8, 0);
    kernel::W32(list + 12, 10);
    kernel::W32(list + 16, 0);
    ctx.ecx = team;
    kernel::CallGuest(ctx, 0x1A72D0, {chances, level});
    static std::mt19937 rng{std::random_device{}()};
    uint32_t rested = 0;
    for (int guard = 0; guard < 10; guard++) {
        if (kernel::R32(list + 8) >= limit) break;
        int best = -1, top = 0;
        for (int i = 0; i < 10; i++) {
            int c = int(kernel::R32(chances + 4 * uint32_t(i)));
            if (c > top) top = c, best = i;
        }
        if (best < 0) break;
        int roll = int(std::uniform_real_distribution<double>(0.0, 1.0)(rng) * 100.0);
        if (roll <= top) {
            ctx.ecx = team;
            kernel::CallGuest(ctx, 0x1CC720, {uint32_t(best), chances, list});
            rested++;
        }
        kernel::W32(chances + 4 * uint32_t(best), 0);
    }
    ctx.esp = saved_esp;
    ctx.ecx = team;
    LOG_FIRST(3, "resting: up to %u rested before a game (%u sat)", limit, rested);
    kernel::Return(ctx, 0, 1);
}

// datafile.txt's records go into a table made for 22,000 (0x66F4A8, set by 0x26E5E0; read here, 0x2C89C0, as the file is
// loaded), and nothing checks: the game has 21,548, and a mod that adds deliveries or other records runs past the end.
X86_EXTERN_FUNC(__imp__sub_002C89C0);
X86_FUNC(sub_002C89C0) {
    if (kernel::R32(0x66F4A8) == 0x55F0) kernel::W32(0x66F4A8, 0x6400);
    __imp__sub_002C89C0(ctx, base);
}
