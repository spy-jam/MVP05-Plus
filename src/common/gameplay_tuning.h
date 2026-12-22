#pragma once
// The Gameplay Adjustments as changes to datafile.txt's records (tuning.cpp makes them; the Launcher's Console Patcher
// makes the same from tools/saves/tuning05.py's gameplay_edits, checked against this by tests/test_gameplay_tuning.py).
// Each number was followed to the code that uses it (FORMAT_NOTES "Gameplay tuning").
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

namespace tuning {

struct Edit {
    std::string record;  // e.g. "batterai"
    std::string field;   // e.g. "BallSpeedMaxMod_BatterPower"
    std::string value;
};

struct Gameplay {  // each at its MVP 05 Default
    uint32_t contact = 100, power = 100, zones = 100;  // percent of the game's effect
    uint32_t blown_calls = 3, arguments = 10;          // percent chances
    uint32_t tired_injuries = 20;                      // the energy (0-100) under which a pitcher gets hurt far more
    uint32_t pitch_pace = 100;                         // percent of the CPU pitchers' time between pitches
};

inline std::vector<Edit> GameplayEdits(const Gameplay& g) {
    std::vector<Edit> out;
    auto num = [](double v) {
        char b[32];
        std::snprintf(b, sizeof b, "%.3f", v);
        return std::string(b);
    };
    auto spread = [&](uint32_t pct, double most, const char* least_field, const char* most_field) {
        if (pct == 100) return;
        double by = most * std::min<uint32_t>(pct, 300) / 100;
        out.push_back({"batterai", least_field, num(1 - by)});
        out.push_back({"batterai", most_field, num(1 + by)});
    };
    spread(g.contact, 0.15, "ContQualityMinMod_ContactAttr4Pitch", "ContQualityMaxMod_ContactAttr4Pitch");
    spread(g.power, 0.15, "BallSpeedMinMod_BatterPower", "BallSpeedMaxMod_BatterPower");
    spread(g.zones, 0.10, "ContQualityMinMod_HotColdZone", "ContQualityMaxMod_HotColdZone");
    if (g.blown_calls != 3)
        for (const char* f : {"FirstBaseProbability", "SecondBaseProbability", "ThirdBaseProbability", "HomeProbability"})
            out.push_back({"blowncall", f, num(std::min<uint32_t>(g.blown_calls, 100) / 100.0)});
    if (g.arguments != 10)
        out.push_back({"arguments", "ProbabilityOnCloseCalls", num(std::min<uint32_t>(g.arguments, 100) / 100.0)});
    if (g.tired_injuries != 20)
        out.push_back({"pitcher", "LowEnergyInjury", num(std::min<uint32_t>(g.tired_injuries, 100) / 100.0)});
    if (g.pitch_pace != 100) {
        static const struct { const char* field; double secs; } kWaits[] = {
            {"CCSameBatter_NoRunners", 0.50}, {"CCNewBatter_NoRunners", 0.75}, {"CCSameBatter_WithRunners", 1.00},
            {"CCNewBatter_WithRunners", 1.00}, {"CCRunnerIncreasesLead", 2.00}, {"CUSameBatter_NoRunners", 1.00},
            {"CUNewBatter_NoRunners", 1.50}, {"CUSameBatter_WithRunners", 1.50}, {"CUNewBatter_WithRunners", 2.00},
            {"CURunnerIncreasesLead", 2.00}};
        for (auto& w : kWaits)
            out.push_back({"pitcher", w.field, num(std::min(5.0, w.secs * g.pitch_pace / 100))});
    }
    return out;
}

}  // namespace tuning
