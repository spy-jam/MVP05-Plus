#include "near_files.h"

#include <algorithm>
#include <cctype>
#include <cstdlib>

namespace nearfiles {

namespace {
// letters, a number and the rest: "f031a.xsh", "bfglv12.xsh"
struct Parts {
    std::string kind, rest;
    int number = -1;
};
Parts Split(const std::string& n) {
    Parts p;
    size_t a = 0;
    while (a < n.size() && std::isalpha(uint8_t(n[a]))) a++;
    size_t b = a;
    while (b < n.size() && std::isdigit(uint8_t(n[b]))) b++;
    if (!a || b == a || b - a > 3 || b == n.size()) return p;
    p.kind = n.substr(0, a);
    p.number = std::atoi(n.substr(a, b - a).c_str());
    p.rest = n.substr(b);
    return p;
}
// a face: g and four letters (five in MVP 06)
bool Face(const std::string& n) {
    return n.size() >= 9 && n.size() <= 10 && n[0] == 'g' && n.compare(n.size() - 4, 4, ".xsh") == 0 &&
           std::all_of(n.begin(), n.end() - 4, [](char c) { return std::isalpha(uint8_t(c)); });
}
}  // namespace

std::vector<std::string> Names(const std::vector<uint8_t>& d) {
    std::vector<std::string> out;
    auto be = [&](size_t at) { return at + 4 <= d.size() ? uint32_t(d[at]) << 24 | d[at + 1] << 16 | d[at + 2] << 8 | d[at + 3] : 0u; };
    if (d.size() < 16 || d[0] != 'B' || d[1] != 'I' || d[2] != 'G') return out;
    size_t at = 16;
    for (uint32_t i = 0, n = std::min<uint32_t>(be(8), 200000); i < n && at + 9 <= d.size(); i++) {
        at += 8;  // (where it is and its size)
        std::string name;
        while (at < d.size() && d[at]) name += char(std::tolower(d[at++]));
        if (at++ >= d.size()) break;  // (cut short: a directory longer than what was read)
        out.push_back(name);
    }
    return out;
}

std::string Instead(const std::set<std::string>& names, std::string name) {
    for (char& c : name) c = char(std::tolower(uint8_t(c)));
    if (Face(name)) {
        if (names.count(name)) return name;
        for (auto i = names.lower_bound(name); i != names.end() && (*i)[0] == 'g'; ++i)
            if (Face(*i) && i->size() == name.size()) return *i;
        for (auto i = names.lower_bound(name); i != names.begin();)
            if (--i; (*i)[0] != 'g') break;
            else if (Face(*i) && i->size() == name.size()) return *i;
        return {};
    }
    const Parts want = Split(name);
    if (want.number < 0) return {};
    std::vector<std::string> together = {want.rest};
    if (want.rest == ".ord" || want.rest == ".orl" || (want.kind == "c" && want.rest == ".xsh")) {
        together = {".ord", ".orl"};
        if (want.kind == "c") together.push_back(".xsh");
    }
    auto whole = [&](const std::string& stem) {
        return std::all_of(together.begin(), together.end(), [&](const std::string& r) { return names.count(stem + r) != 0; });
    };
    if (whole(name.substr(0, name.size() - want.rest.size()))) return name;
    // a club's other uniform, or its number font: its "a", before another club's
    const bool club = (want.kind == "u" || want.kind == "f") && want.rest.size() == 5;
    if (club)
        if (std::string a = name.substr(0, name.size() - 5) + "a.xsh"; names.count(a)) return a;
    std::string best;
    int far = 1000;
    for (bool any : {false, true}) {  // (a uniform or number font: with another letter when nobody has this one)
        if (any && (!club || !best.empty())) break;
        for (auto i = names.lower_bound(want.kind); i != names.end() && i->compare(0, want.kind.size(), want.kind) == 0; ++i) {
            const Parts p = Split(*i);
            if (p.number < 0 || p.kind != want.kind || (any ? p.rest.size() != want.rest.size() : p.rest != want.rest)) continue;
            const int d = std::abs(p.number - want.number);
            if (d >= far || (!any && !whole(i->substr(0, i->size() - want.rest.size())))) continue;
            far = d;
            best = *i;
        }
    }
    // (none is whole: the file itself when it's there)
    return best.empty() && names.count(name) ? name : best;
}

}  // namespace nearfiles
