#pragma once
// Draft class from MVP 06 (the Launcher's Tools > Draft Class): college players picked out of an MVP 06 save, for one
// dynasty's winters. The Launcher writes them to "draft class/<the dynasty's save folder>.txt" beside the exe
// (tools/saves/draft05.py has the format); each winter, once the game has made its rookies (hooks.cpp, 0x4842F0), they
// take those rookies' places by position, their ratings fitted to the rookies' own. Who was used, and in which winter,
// goes to "<...>-used.txt", so nobody comes twice.
//
// This half is plain C++ with nothing of the game in it: the class read, matched and fitted (tested by
// tools/tests/test_draft_class.py). hooks.cpp reads the rookies and writes the result.
#include <array>
#include <cstdint>
#include <functional>
#include <random>
#include <set>
#include <string>
#include <vector>

namespace draftclass {

// the ratings of the player's table, in this order (the game's fields kRatingField)
enum Rating { kBunting, kSpeed, kArm, kAccuracy, kFielding, kRange, kDurability, kDiscipline, kStealing, kRunning, kRatings };
inline constexpr std::array<uint32_t, kRatings> kRatingField = {0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11, 0x12, 0x13, 0x14, 0x15};
enum Hitting { kContactL, kPowerL, kContactR, kPowerR, kHitting };  // (field 0 or 1, against hand 0 or 1)

struct Pitch {
    int type = 0;  // 0 none, 1-14 as the game's
    int movement = 0, control = 0, velocity = 0, way = 0;
    bool operator==(const Pitch&) const = default;
};
struct Pitching {
    int stamina = 0, pickoff = 0, control = 0, velocity = 0, delivery = 0;
    std::array<Pitch, 4> pitches{};
    bool operator==(const Pitching&) const = default;
};
struct Looks {
    int skin = 0, face = 0, hair = 0, hair_colour = 0, facial_hair = 0;
    bool operator==(const Looks&) const = default;
};

struct Prospect {  // a player of the class file, best first; his ratings MVP 06's
    std::string id, first, last, college;
    int year = 2;  // 2 a junior, 3 a senior
    int position = 0, second = 0, bats = 0, throws = 0, number = 0, height = 0, weight = 0, skin = 0, stance = 0;
    std::array<int, kRatings> ratings{};
    std::array<int, kHitting> hitting{};
    std::array<int, 6> spray{};  // left, center, right: against left-handers, then right-handers
    Pitching pitching;
};

struct Rookie {  // one the game made
    uint32_t key = 0;
    int position = 0, star = 0;
    double age = 19;
    std::array<int, kRatings> ratings{};
    std::array<int, kHitting> hitting{};
    Pitching pitching;
    Looks looks;
};

struct Drafted {  // a rookie who becomes a player of the class
    size_t rookie = 0, prospect = 0;
    int age = 21;  // give or take half a year
    std::array<int, kRatings> ratings{};
    std::array<int, kHitting> hitting{};  // (a pitcher's stay as they were made)
    Pitching pitching;
    Looks looks;
};

inline bool Pitches(int position) { return position == 0 || position == 10; }

std::vector<Prospect> Read(const std::string& text);  // (a line that can't be read is left out)

// What a rookie's rating (0 to top) would have grown to after this many springs of the game's development, by its own
// tables' averages for 18- to 21-year-olds. College players come in at 21 and 22, the game's rookies at 18 to 20.
double Grown(double rating, double years, int top, bool pitching);

// The class in the rookies' places. By position, the best players get the places with the most stars; each rating is
// spread as the replaced rookies' own were, by who has more of it. Skipped: the ids in used and the names in taken.
std::vector<Drafted> Fit(const std::vector<Prospect>& cls, const std::vector<Rookie>& rookies,
                         const std::set<std::string>& used, const std::set<std::string>& taken, std::mt19937& rng);

struct Used {
    int winter = 0;
    std::string id, first, last, college;
    uint32_t key = 0;
    int year = 2, position = 0;
};
std::vector<Used> ReadUsed(const std::string& text);
std::string WriteUsed(const std::vector<Used>& all);

// ---- draft_files.cpp ---------------------------------------------------------------------------------------------
void Watch();                  // at start, before boot: notes which saves the game opens
std::string CurrentDynasty();  // the save folder of the dynasty (or owner mode) it opened last, or ""
std::string Load(const std::string& dynasty, bool used);  // the class, or who was used; "" if there's none
bool Save(const std::string& dynasty, const std::vector<Used>& all);

}  // namespace draftclass
