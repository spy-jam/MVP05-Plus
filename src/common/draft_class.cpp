// See draft_class.h.
#include "draft_class.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <sstream>

namespace draftclass {
namespace {

std::vector<std::string> Split(const std::string& s, char by) {
    std::vector<std::string> out;
    size_t a = 0;
    while (true) {
        size_t b = s.find(by, a);
        out.push_back(s.substr(a, b == std::string::npos ? std::string::npos : b - a));
        if (b == std::string::npos) return out;
        a = b + 1;
    }
}

bool Ints(const std::string& s, size_t n, std::vector<int>& out) {
    out.clear();
    for (auto& p : Split(s, ',')) {
        char* end = nullptr;
        long v = std::strtol(p.c_str(), &end, 10);
        if (end == p.c_str() || *end || v < 0 || v > 100000) return false;
        out.push_back(int(v));
    }
    return out.size() == n;
}

template <class F>
void EachLine(const std::string& text, F f) {
    for (auto& l : Split(text, '\n')) {
        if (!l.empty() && l.back() == '\r') l.pop_back();
        if (!l.empty()) f(l);
    }
}

// a pitch's slowest and fastest by its type (the game's table 0x6361AC), 1-14
constexpr int kSpeeds[15][2] = {{77, 100}, {70, 86}, {68, 84}, {58, 73}, {75, 82}, {80, 95}, {79, 93}, {78, 91},
                                {86, 97},  {81, 96}, {69, 85}, {75, 88}, {63, 71}, {65, 80}, {73, 86}};

// MVP 06's skin tones (Fair, Tan, Pale, Olive, Dark, Darker) among 05's 1-10 (rookie.big's ethnic.csv: 1-2, 3, 4-6, 7-10
// its four groups)
constexpr int kSkins[6][2] = {{1, 1}, {2, 2}, {1, 1}, {4, 6}, {7, 8}, {9, 10}};

// the players' values in the order of the pool's: whoever has the most gets the most
std::vector<int> Spread(const std::vector<int>& theirs, std::vector<double> pool, int top, std::mt19937& rng) {
    std::vector<int> out(theirs.size(), 0);
    if (theirs.empty() || pool.empty()) return out;
    std::sort(pool.begin(), pool.end());
    std::vector<size_t> by(theirs.size());
    for (size_t i = 0; i < by.size(); i++) by[i] = i;
    std::shuffle(by.begin(), by.end(), rng);  // (ties)
    std::stable_sort(by.begin(), by.end(), [&](size_t a, size_t b) { return theirs[a] < theirs[b]; });
    for (size_t i = 0; i < by.size(); i++) {
        double at = by.size() == 1 ? 0.5 * double(pool.size() - 1) : double(i) * double(pool.size() - 1) / double(by.size() - 1);
        out[by[i]] = std::clamp(int(std::lround(pool[size_t(std::lround(at))])), 0, top);
    }
    return out;
}

constexpr int kFastball = 101;  // the most a fastball's velocity can be (a spring adds about half a mile an hour)

std::string Name(const std::string& first, const std::string& last) { return first + " " + last; }

}  // namespace

std::vector<Prospect> Read(const std::string& text) {
    std::vector<Prospect> out;
    EachLine(text, [&](const std::string& l) {
        auto f = Split(l, '\t');
        if (f.size() != 11 || f[0] != "player") return;
        Prospect p;
        p.id = f[1];
        p.first = f[2].substr(0, 11);
        p.last = f[3].substr(0, 15);
        p.college = f[4];
        std::vector<int> v;
        if (p.last.empty() || !Ints(f[5], 10, v)) return;
        p.year = v[0], p.position = v[1], p.second = v[2], p.bats = v[3], p.throws = v[4], p.number = v[5];
        p.height = v[6], p.weight = v[7], p.skin = v[8], p.stance = v[9];
        if (p.position > 10 || p.position == 9 || p.second > 13 || p.bats > 2 || p.throws > 1 || p.number > 99 ||
            p.height > 63 || p.weight > 255 || p.skin > 5 || p.stance > 101)  // (MVP 06's with them)
            return;
        if (!Ints(f[6], kRatings, v)) return;
        std::copy(v.begin(), v.end(), p.ratings.begin());
        if (!Ints(f[7], kHitting, v)) return;
        std::copy(v.begin(), v.end(), p.hitting.begin());
        if (!Ints(f[8], 6, v) || v[0] + v[1] + v[2] != 100 || v[3] + v[4] + v[5] != 100) return;
        std::copy(v.begin(), v.end(), p.spray.begin());
        if (Pitches(p.position)) {
            if (!Ints(f[9], 5, v) || v[4] > 85) return;  // (MVP 06's with them)
            p.pitching.stamina = v[0], p.pitching.pickoff = v[1], p.pitching.control = v[2], p.pitching.velocity = v[3];
            p.pitching.delivery = v[4];
            if (!Ints(f[10], 20, v)) return;
            for (size_t i = 0; i < 4; i++) {
                Pitch& q = p.pitching.pitches[i];
                q = {v[5 * i], v[5 * i + 1], v[5 * i + 2], v[5 * i + 3], v[5 * i + 4]};
                if (q.type > 14 || q.way > 7) return;
            }
        }
        out.push_back(std::move(p));
    });
    return out;
}

double Grown(double rating, double years, int top, bool pitching) {
    // a spring's average gain, in hundredths of the rating's range, with its chance of a gain (nearly always until 21)
    for (; years > 0; years -= 1) {
        double at = 100 * rating / top;
        double gain = top == kFastball ? 0.6 : pitching ? (top > 15 ? 2 : 0) : at < 40 ? 6 : at < 60 ? 5 : at < 80 ? 3.5 : 2;
        if (top == 15 && gain > 0) gain -= 3;  // (whole steps of 0-15: most small gains are lost)
        rating += std::max(gain, 0.0) * top / 100 * std::min(years, 1.0);
    }
    return std::min(rating, double(top));
}

std::vector<Drafted> Fit(const std::vector<Prospect>& cls, const std::vector<Rookie>& rookies,
                         const std::set<std::string>& used, const std::set<std::string>& taken, std::mt19937& rng) {
    std::vector<Drafted> out;
    std::set<std::string> names = taken;
    std::map<int, std::vector<size_t>> places;
    for (size_t i = 0; i < rookies.size(); i++) places[rookies[i].position].push_back(i);
    for (auto& [position, slots] : places) {
        bool pitches = Pitches(position);
        auto good = [&](const Rookie& r) {
            if (pitches) return r.pitching.stamina / 2 + r.pitching.control + 3 * r.pitching.velocity;
            return r.hitting[0] + r.hitting[1] + r.hitting[2] + r.hitting[3] + r.ratings[kSpeed];
        };
        std::stable_sort(slots.begin(), slots.end(), [&](size_t a, size_t b) {
            return std::pair(rookies[a].star, good(rookies[a])) > std::pair(rookies[b].star, good(rookies[b]));
        });
        std::vector<size_t> who;
        for (size_t i = 0; i < cls.size() && who.size() < slots.size(); i++)
            if (cls[i].position == position && !used.count(cls[i].id) &&
                names.insert(Name(cls[i].first, cls[i].last)).second)
                who.push_back(i);
        size_t n = who.size(), first = out.size();
        if (!n) continue;
        for (size_t i = 0; i < n; i++) {
            Drafted d;
            d.rookie = slots[i], d.prospect = who[i];
            d.age = cls[who[i]].year >= 3 ? 22 : 21;
            d.hitting = rookies[slots[i]].hitting;
            out.push_back(d);
        }
        // one rating: what the class's players have of it, and the replaced rookies' as they'd be at the class's age
        auto fit = [&](int top, bool pitching, auto theirs, auto made, auto put) {
            std::vector<int> a;
            std::vector<double> pool;
            for (size_t i = 0; i < n; i++) {
                a.push_back(theirs(cls[who[i]]));
                const Rookie& r = rookies[slots[i]];
                pool.push_back(Grown(made(r), std::clamp(out[first + i].age - r.age, 0.0, 5.0), top, pitching));
            }
            auto v = Spread(a, pool, top, rng);
            for (size_t i = 0; i < n; i++) put(out[first + i], v[i]);
        };
        for (size_t k = 0; k < kRatings; k++)
            fit(k == kSpeed ? 100 : 15, pitches || k == kSpeed, [k](const Prospect& p) { return p.ratings[k]; },
                [k](const Rookie& r) { return r.ratings[k]; }, [k](Drafted& d, int v) { d.ratings[k] = v; });
        if (!pitches) {
            for (size_t k = 0; k < kHitting; k++)
                fit(100, false, [k](const Prospect& p) { return p.hitting[k]; },
                    [k](const Rookie& r) { return r.hitting[k]; }, [k](Drafted& d, int v) { d.hitting[k] = v; });
        } else {
            fit(100, true, [](const Prospect& p) { return p.pitching.stamina; },
                [](const Rookie& r) { return r.pitching.stamina; }, [](Drafted& d, int v) { d.pitching.stamina = v; });
            fit(100, true, [](const Prospect& p) { return p.pitching.control; },
                [](const Rookie& r) { return r.pitching.control; }, [](Drafted& d, int v) { d.pitching.control = v; });
            fit(15, true, [](const Prospect& p) { return p.pitching.pickoff; },
                [](const Rookie& r) { return r.pitching.pickoff; }, [](Drafted& d, int v) { d.pitching.pickoff = v; });
            fit(kFastball, true, [](const Prospect& p) { return p.pitching.velocity; },
                [](const Rookie& r) { return r.pitching.velocity; }, [](Drafted& d, int v) { d.pitching.velocity = v; });
            // the other pitches: his own types and breaks; control and movement spread over every one of theirs
            std::vector<int> control, movement;
            std::vector<double> controls, movements;
            for (size_t i = 0; i < n; i++) {
                for (auto& q : cls[who[i]].pitching.pitches)
                    if (q.type) control.push_back(q.control), movement.push_back(q.movement);
                const Rookie& r = rookies[slots[i]];
                for (auto& q : r.pitching.pitches)
                    if (q.type) {
                        controls.push_back(Grown(q.control, std::clamp(out[first + i].age - r.age, 0.0, 5.0), 100, true));
                        movements.push_back(q.movement);
                    }
            }
            control = Spread(control, controls, 100, rng);
            movement = Spread(movement, movements, 15, rng);
            size_t at = 0;
            for (size_t i = 0; i < n; i++) {
                const Pitching& his = cls[who[i]].pitching;
                Pitching& p = out[first + i].pitching;
                p.delivery = his.delivery;
                p.velocity = std::clamp(p.velocity, kSpeeds[0][0], kSpeeds[0][1]);
                for (size_t k = 0; k < 4; k++) {
                    Pitch q = his.pitches[k];
                    if (q.type) {
                        q.control = control[at], q.movement = movement[at++];
                        // as far under his fastball as it was, within its type's speeds and 2 under the fastball
                        int v = p.velocity - std::max(his.velocity - q.velocity, 2);
                        q.velocity = std::min(std::clamp(v, kSpeeds[q.type][0], kSpeeds[q.type][1]), p.velocity - 2);
                    } else {
                        q = {};
                    }
                    p.pitches[k] = q;
                }
            }
        }
    }
    // looks: skin, face and hair go together (each face is one skin tone's), so a whole set of a rookie's with a tone
    // like his
    for (auto& d : out) {
        auto [lo, hi] = kSkins[cls[d.prospect].skin];
        std::vector<const Looks*> some;
        for (auto& r : rookies)
            if (r.looks.skin >= lo && r.looks.skin <= hi) some.push_back(&r.looks);
        d.looks = some.empty() ? rookies[d.rookie].looks
                               : *some[std::uniform_int_distribution<size_t>(0, some.size() - 1)(rng)];
    }
    return out;
}

std::vector<Used> ReadUsed(const std::string& text) {
    std::vector<Used> out;
    EachLine(text, [&](const std::string& l) {
        auto f = Split(l, '\t');
        if (f.size() != 8 || f[0].empty() || f[0][0] < '0' || f[0][0] > '9') return;
        Used u;
        u.winter = std::atoi(f[0].c_str());
        u.key = uint32_t(std::strtoul(f[1].c_str(), nullptr, 16));
        u.id = f[2], u.first = f[3], u.last = f[4], u.college = f[5];
        u.year = std::atoi(f[6].c_str()), u.position = std::atoi(f[7].c_str());
        out.push_back(std::move(u));
    });
    return out;
}

std::string WriteUsed(const std::vector<Used>& all) {
    std::string out = "winter\tplayer\tid\tfirst\tlast\tcollege\tyear\tposition\n";
    char b[64];
    for (auto& u : all) {
        std::snprintf(b, sizeof b, "%d\t%08X\t", u.winter, unsigned(u.key));
        out += b + u.id + '\t' + u.first + '\t' + u.last + '\t' + u.college;
        std::snprintf(b, sizeof b, "\t%d\t%d\n", u.year, u.position);
        out += b;
    }
    return out;
}

}  // namespace draftclass
