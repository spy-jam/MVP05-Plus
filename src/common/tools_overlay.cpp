#include "tools_overlay.h"
#include "save_notice.h"

#include <algorithm>
#include <cmath>
#include <atomic>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <vector>
#include <chrono>
#include <cstdio>
#include <mutex>
#include <string>
#include <thread>

#ifndef XBE_UWP
#ifndef NOMINMAX
#define NOMINMAX  // (std::max below)
#endif
#include <windows.h>
#endif
#include "app/app.h"
#include "audio/audio.h"
#include "gpu/backend.h"
#include "core/log.h"
#include "kernel/kernel.h"
#include "imgui.h"
#include "dbtools.h"
#include "standings.h"

namespace tools {

uint32_t g_season_games = standings::kFullSeason;
uint32_t g_pitcher_recovery = 100;
uint32_t g_injury_length = 100;
bool g_injury_season = false;
uint32_t g_energy_recovery = 30;
uint32_t g_energy_tired = 60;
uint32_t g_cpu_budget_growth = 60;
uint32_t g_sim_hitting = 100;
bool g_sim_cpu_bonus_off = false;
uint32_t g_cpu_rest = 0;
uint32_t g_energy_use = 100;
uint32_t g_dynasty_trainer = 35;
uint32_t g_cpu_rest_max = 2;
std::atomic<int> g_fo_grade{-1};
std::atomic<float> g_fo_budget_change{0.0f};
uint32_t g_playing_time_hitters = 100, g_playing_time_pitchers = 100;
uint32_t g_pt_custom[8] = {};
uint32_t g_playing_time_closers = 20;
bool g_happiness_debug = false;
bool g_prog_fix_slips = false, g_prog_equal = false, g_prog_playing_time = false;
bool g_award_full_season = true;  // on unless the settings say false
uint32_t g_chemistry_effect = 100;
uint32_t g_memory_mb = 64;
bool g_player_full_detail = true;  // on unless the settings say false
uint32_t g_rain = 0;
bool g_daylight_parks = false;
bool g_gamecube_camera = false;
uint32_t g_console_lighting = 0;
uint32_t g_audio_output = 0;
bool g_gamecube_bars = false;
bool g_sharp_pixels = false;
bool g_gamecube_loudness = false, g_gamecube_stereo = false;
uint32_t g_dev_balance = 100, g_top_ratings = 100;
uint32_t g_rookie_06 = 0;
bool g_rookie_pitches = false;
uint32_t g_dev_speed = 100, g_aging = 100, g_retirement = 100, g_contract_prices = 100, g_resign_chance = 100,
         g_rookie_quality = 0;
uint32_t g_contact_effect = 100, g_power_effect = 100, g_zone_effect = 100, g_blown_calls = 3, g_arguments = 10,
         g_tired_injuries = 20, g_pitch_pace = 100, g_repeat_pitches = 8;
bool g_unlock_all = false;
std::atomic<int> g_unlock_request{0};
std::atomic<int> g_points_request{0};
std::atomic<int> g_debug_menu_request{0};
std::atomic<float> g_budget_now{-1.0f}, g_budget_want{0.0f};
std::atomic<int> g_budget_request{0};
std::atomic<uint32_t> g_points_amount{10000};

void ApplyDisplaySound() {
    // the GameCube bars: its NTSC picture is 640x448 (GXAdjustForOverscan by 16 lines, at 0x803D8A90 in its
    // mvp.elf), shown in the TV's 480 lines with black bands above and below; the game's projection isn't
    // changed for it, so the whole picture is 448/480 as tall
    gpu::g_picture_height = g_gamecube_bars ? 448.0f / 480.0f : 1.0f;
    // sharp pixels: a GameCube in 480p on a TV shows its 640x480 with hard pixel edges (the text and menus
    // crisp, the field's edges stepped); drawn at the console's own 480 and enlarged in solid blocks to match
    gpu::g_sharp_pixels = g_sharp_pixels;
    // the GameCube sound. Loudness, from the code: both run the same EA sound library with the same volume steps, but
    // the Xbox's DirectSound takes 600 mB (6 dB, x 0.501) off every buffer (0x54B083; the game never changes it) and
    // the GameCube hands its mixer the full volume (x 32767 at 0x803AE858), with no compressor (0x803AF7F0): x 2.
    // Width, by ear and recording only: the sides 1.4 dB further below the middle in the same music, about 3 dB in
    // play. The code doesn't give a reason: the GameCube always mixes for Dolby Pro Logic II (mode 8, 0x8001CCC0),
    // whose front left and right (+-45 degrees) are full left and right, as the Xbox's five speakers have them
    audio::g_output = std::min<uint32_t>(g_audio_output, audio::kSurround);
    audio::g_output_gain = g_gamecube_loudness ? 2.0f : 1.0f;
    audio::g_output_width = g_gamecube_stereo ? 0.8f : 1.0f;
}

namespace {

constexpr uint32_t kVkF10 = 0x79, kVkF9 = 0x78, kVkEscape = 0x1B, kWmKeyDown = 0x0100, kWmSysKeyDown = 0x0104;
constexpr int kVkShift = 0x10, kVkControl = 0x11;
constexpr uint16_t kStart = 1u << 4, kBack = 1u << 5;
constexpr auto kHold = std::chrono::milliseconds(1000);

std::atomic<bool> g_open{false};
std::atomic<bool> g_focus{false};  // the menu just opened: focus it
float g_scale = 1.0f;  // the menu's size for this screen, set each frame
std::atomic<bool> g_toggle{false};  // asked for from the pad thread, done in Ui

// the pads while the menu is open, for ImGui's gamepad navigation: any controller moves it
struct Seen {
    uint16_t buttons = 0;
    uint8_t analog[8] = {};
    int16_t lx = 0, ly = 0;
};
std::mutex g_pad_lock;
Seen g_ports[4];

// the short season tool's state, kept between frames
struct Season {
    std::atomic<int> state{0};  // 0 idle, 1 searching, 2 found, 3 not found, 4 written, 5 gone
    standings::Table table;
    std::thread worker;
} g_season;

// Team Changer (tywiggins' MVP2005TeamChanger, ported): control of another organization in the dynasty
struct TeamChange {
    int current = -2;  // -2 not looked yet, -1 not found
    int pick = 0;
    int done = -1;     // the organization just given control, for the message
} g_team;

// Playoffs Editor (from tywiggins' MVP2005PlayoffsCreator): the teams of a playoff round, before its first game
struct PlayoffsState {
    bool looked = false;
    std::vector<dbtools::Series> round;
    std::vector<int> pick;  // per team of the round (home, away, home, away, ...): the organization picked
    std::string why;        // why there's no round, or why a change was refused
    std::string done;       // what was changed, for the message
} g_po;

int g_tab = 0, g_turn = 0;  // the tab that's open, and where the triggers ask to go from it

void Toggle() {
    bool open = !g_open.load();
    g_open = open;
    ImGuiIO& io = ImGui::GetIO();
    io.MouseDrawCursor = open;  // the game hides the system cursor in fullscreen
    if (open && g_season.state != 1 && g_season.state != 2) g_season.state = 0;
    if (open) g_team = {};  // the Team Changer looks again
    if (open) g_po = {};    // and the Playoffs Editor
    g_focus = open;
    LOGR("tools: menu %s", open ? "opened" : "closed");
}

void FeedPad() {
    ImGuiIO& io = ImGui::GetIO();
    uint16_t b = 0;
    uint8_t an[8] = {};
    int lx = 0, ly = 0;
    {
        std::lock_guard lock(g_pad_lock);
        for (auto& s : g_ports) {
            b |= s.buttons;
            for (int i = 0; i < 8; i++) an[i] = std::max(an[i], s.analog[i]);
            if (std::abs(s.lx) > std::abs(lx)) lx = s.lx;
            if (std::abs(s.ly) > std::abs(ly)) ly = s.ly;
        }
    }
    io.BackendFlags |= ImGuiBackendFlags_HasGamepad;
    io.AddKeyEvent(ImGuiKey_GamepadDpadUp, (b & 1) || ly > 16000);
    io.AddKeyEvent(ImGuiKey_GamepadDpadDown, (b & 2) || ly < -16000);
    io.AddKeyEvent(ImGuiKey_GamepadDpadLeft, (b & 4) || lx < -16000);
    io.AddKeyEvent(ImGuiKey_GamepadDpadRight, (b & 8) || lx > 16000);
    io.AddKeyEvent(ImGuiKey_GamepadFaceDown, an[0] > 64);   // A: activate
    io.AddKeyEvent(ImGuiKey_GamepadFaceRight, an[1] > 64);  // B: back
    static bool was_l = false, was_r = false;  // the triggers switch tabs, once a press
    const bool l = an[6] > 64, r = an[7] > 64;
    g_turn = int(r && !was_r) - int(l && !was_l);
    was_l = l;
    was_r = r;
}

void Help(const char* text) {
    ImGui::PushTextWrapPos(ImGui::GetContentRegionAvail().x + ImGui::GetCursorPosX());
    ImGui::TextDisabled("%s", text);
    ImGui::PopTextWrapPos();
}

// the season's length: the schedule picked on the Launcher's Schedule tab (season_games in mvp05-settings.toml)
int SeasonGames() {
    return g_season_games >= 1 && g_season_games <= uint32_t(standings::kFullSeason) ? int(g_season_games)
                                                                                     : standings::kFullSeason;
}

void ShortSeason() {
    Help("Every team's record projected to 162 games, keeping its winning percentage. Short seasons don't need it: "
         "they end on their own. It's for a dynasty stuck at the end of a short season from an older MVP05-Plus: on "
         "the season screen, find the standings here, check them, and write them projected to 162 games. Then advance "
         "to the playoffs and save.");
    ImGui::Spacing();
    int games = SeasonGames();
    ImGui::Text("This season: %d games (your Schedule tab's)", games);
    if (games == standings::kFullSeason) {
        Help("A 162-game season needs nothing projected. If this season plays a shorter schedule, pick it on the "
             "Launcher's Schedule tab, then restart the game.");
        return;
    }
    int state = g_season.state;
    bool busy = state == 1;
    ImGui::BeginDisabled(busy);
    if (ImGui::Button("Find the standings")) {
        if (g_season.worker.joinable()) g_season.worker.join();
        g_season.state = 1;
        g_season.worker = std::thread([games] {
            standings::Table t;
            bool ok = standings::Find(games, t);
            if (ok) g_season.table = t;
            if (ok) LOGR("tools: standings for %d games found at %08X, format %c", games, t.va, t.format);
            else LOGR("tools: standings for %d games not found", games);
            g_season.state = ok ? 2 : 3;
        });
    }
    ImGui::EndDisabled();
    switch (state) {
        case 1: ImGui::Text("Searching the game's memory..."); break;
        case 3:
            ImGui::TextColored({1, 0.45f, 0.4f, 1}, "No %d-game standings found.", games);
            Help("Be on the dynasty's season screen after the last regular season game.");
            break;
        case 4: ImGui::TextColored({0.4f, 0.9f, 0.5f, 1}, "Written. Now advance to the playoffs, then save."); break;
        case 5:
            ImGui::TextColored({1, 0.45f, 0.4f, 1}, "The standings changed or moved: nothing written. Find them again.");
            break;
        default: break;
    }
    if (state != 2 && state != 4) return;
    ImGui::Spacing();
    if (state == 2) {
        if (ImGui::Button("Write the standings, projected to 162 games")) {
            g_season.state = standings::Write(games, g_season.table) ? 4 : 5;
            LOGR("tools: projected standings %s", g_season.state == 4 ? "written" : "not written, they moved");
        }
        ImGui::SameLine();
        if (ImGui::Button("Cancel")) g_season.state = 0;
    }
    // the table scrolls, in what's left of 90% of the screen's height
    float top = ImGui::GetCursorScreenPos().y - ImGui::GetWindowPos().y;
    float room = ImGui::GetIO().DisplaySize.y * 0.9f - top - ImGui::GetStyle().WindowPadding.y * 2;
    float height = std::clamp(room, 120.0f, 400.0f * g_scale);
    if (ImGui::BeginTable("standings", 6, ImGuiTableFlags_Borders | ImGuiTableFlags_SizingFixedFit |
                                              ImGuiTableFlags_ScrollY, ImVec2(0, height))) {
        for (int c = 0; c < 2; c++) {
            ImGui::TableSetupColumn("Team");
            ImGui::TableSetupColumn("Now");
            ImGui::TableSetupColumn("162 games");
        }
        ImGui::TableHeadersRow();
        for (int i = 0; i < standings::kTeams / 2; i++) {
            ImGui::TableNextRow();
            for (int j : {i, i + standings::kTeams / 2}) {
                auto r = g_season.table.records[size_t(j)];
                auto p = standings::Project(r);
                ImGui::TableNextColumn();
                ImGui::TextUnformatted(standings::kTeamNames[j]);
                ImGui::TableNextColumn();
                ImGui::Text("%d-%d", r.wins, r.losses);
                ImGui::TableNextColumn();
                ImGui::Text("%d-%d", p.wins, p.losses);
            }
        }
        ImGui::EndTable();
    }
}

void TeamChanger() {
    Help("Take over another organization in your dynasty or owner mode. Load the save first. After changing, save it "
         "to keep it. Based on tywiggins' Team Changer.");
    ImGui::Spacing();
    if (g_team.current == -2 || ImGui::Button("Look again")) {
        g_team.current = dbtools::ControlledOrg();
        if (g_team.current >= 0 && g_team.done < 0) g_team.pick = g_team.current;
    }
    if (g_team.current < 0) {
        ImGui::TextColored({1, 0.45f, 0.4f, 1}, "No dynasty or owner mode save found: load one, then Look again.");
        return;
    }
    ImGui::Text("You control: the %s", dbtools::kOrgNames[g_team.current]);
    ImGui::SetNextItemWidth(260 * g_scale);
    if (ImGui::BeginCombo("##org", dbtools::kOrgNames[g_team.pick], ImGuiComboFlags_HeightLarge)) {
        ImGui::SetWindowFontScale(g_scale);  // the list is a window of its own: scaled like the menu
        for (int k = 0; k < dbtools::kOrgCount; k++)
            if (ImGui::Selectable(dbtools::kOrgNames[k], k == g_team.pick)) g_team.pick = k;
        ImGui::EndCombo();
    }
    ImGui::SameLine();
    ImGui::BeginDisabled(g_team.pick == g_team.current);
    if (ImGui::Button("Take control")) {
        if (dbtools::SetControlledOrg(g_team.pick)) {
            g_team.done = g_team.pick;
            g_team.current = dbtools::ControlledOrg();
        } else {
            g_team.current = -1;
        }
    }
    ImGui::EndDisabled();
    if (g_team.done >= 0 && g_team.done == g_team.current)
        ImGui::TextColored({0.4f, 0.9f, 0.5f, 1}, "Done: you control the %s. Save the dynasty to keep it.",
                           dbtools::kOrgNames[g_team.done]);
}

void PlayoffsLook() {
    g_po.round = dbtools::Playoffs(g_po.why);
    g_po.pick.clear();
    for (const auto& x : g_po.round) {
        g_po.pick.push_back(x.home);
        g_po.pick.push_back(x.away);
    }
    g_po.looked = true;
}

void PlayoffsCreator() {
    Help("Choose who plays in the playoffs. When a playoff round has started (before its first game), pick a new "
         "organization for any team and change them. Each series keeps its dates and home field. Then save the "
         "dynasty. Based on tywiggins' Playoffs Creator.");
    ImGui::Spacing();
    if (ImGui::Button("Look again") || !g_po.looked) {
        if (g_po.looked) g_po.done.clear();
        PlayoffsLook();
    }
    if (g_po.round.empty()) {
        ImGui::TextColored({1, 0.45f, 0.4f, 1}, "%s", g_po.why.c_str());
        return;
    }
    bool changed = false;
    for (size_t i = 0; i < g_po.round.size(); i++) {
        ImGui::Text("Series %d:", int(i + 1));
        for (int side = 0; side < 2; side++) {
            int& v = g_po.pick[2 * i + side];
            ImGui::SameLine();
            if (side) {
                ImGui::TextUnformatted("vs");
                ImGui::SameLine();
            }
            ImGui::SetNextItemWidth(200 * g_scale);
            ImGui::PushID(int(2 * i + side));
            if (ImGui::BeginCombo("##t", dbtools::kOrgNames[v], ImGuiComboFlags_HeightLarge)) {
                ImGui::SetWindowFontScale(g_scale);
                for (int k = 0; k < dbtools::kOrgCount; k++)
                    if (ImGui::Selectable(dbtools::kOrgNames[k], k == v)) v = k;
                ImGui::EndCombo();
            }
            ImGui::PopID();
            int was = side ? g_po.round[i].away : g_po.round[i].home;
            changed |= v != was;
        }
        if (i == 0) {
            ImGui::SameLine();
            ImGui::TextDisabled("(home first)");
        }
    }
    ImGui::BeginDisabled(!changed);
    if (ImGui::Button("Change the teams")) {
        int to[dbtools::kOrgCount];
        for (int k = 0; k < dbtools::kOrgCount; k++) to[k] = k;
        std::string what;
        for (size_t i = 0; i < g_po.round.size(); i++)
            for (int side = 0; side < 2; side++) {
                int was = side ? g_po.round[i].away : g_po.round[i].home, now = g_po.pick[2 * i + side];
                to[was] = now;
                if (now != was)
                    what += std::string(what.empty() ? "" : ", ") + "the " + dbtools::kOrgNames[now] +
                            " in place of the " + dbtools::kOrgNames[was];
            }
        std::string why;
        if (dbtools::SetPlayoffTeams(to, why)) {
            g_po.done = "Done: the playoffs have " + what + ". Save the dynasty to keep it.";
            PlayoffsLook();
        } else {
            g_po.done.clear();
            g_po.why = why;
        }
    }
    ImGui::EndDisabled();
    if (!g_po.done.empty()) {
        ImGui::PushTextWrapPos(ImGui::GetContentRegionAvail().x + ImGui::GetCursorPosX());
        ImGui::TextColored({0.4f, 0.9f, 0.5f, 1}, "%s", g_po.done.c_str());
        ImGui::PopTextWrapPos();
    } else if (!g_po.why.empty()) {
        ImGui::TextColored({1, 0.45f, 0.4f, 1}, "%s", g_po.why.c_str());
    }
}

// a memory capture for working out the game (Ctrl+Shift+F9, any time; F12 is the screenshot key): the whole of the game's memory to
// logs/memory-<date>-<time>.bin, written on its own thread; what happened is logged and shown in the Tools menu
std::atomic<bool> g_capturing{false};
std::mutex g_capture_lock;
std::string g_capture_note;

// guest memory, read and written with care: the pointers may be stale or unset outside a dynasty
bool Guest(uint32_t va) { return va >= 0x10000 && va < 0xF0000000u; }
uint32_t Ptr(uint32_t va) { return Guest(va) ? kernel::R32(va) : 0; }
float GetF(uint32_t va) {
    float f;
    uint32_t b = kernel::R32(va);
    std::memcpy(&f, &b, 4);
    return f;
}
void SetF(uint32_t va, float f) {
    uint32_t b;
    std::memcpy(&b, &f, 4);
    kernel::W32(va, b);
}

// Extras: EA's own "Unlock All Unlockables" and "Add Points" (from their debug menu), for the profile signed in
void Extras() {
    Help("Unlock everything: every stadium, team, player, jersey and Legend the game hides behind MVP points, for the "
         "profile you're signed in with. Save your profile afterwards to keep it.");
    int st = g_unlock_request.load();
    if (st == 1) {
        ImGui::TextUnformatted("Unlocking...");
    } else if (ImGui::Button("Unlock everything")) {
        g_unlock_request = 1;
    }
    if (st == 2) ImGui::TextColored(ImVec4(0.4f, 0.9f, 0.4f, 1), "Done. Save your profile to keep it.");
    if (st == 3) ImGui::TextColored(ImVec4(1, 0.6f, 0.3f, 1), "Sign in with a profile first, then try again.");
    ImGui::Separator();
    Help("MVP points for the profile you're signed in with (spent on unlockables in the MVP Store).");
    static int amount = 10000;
    ImGui::SetNextItemWidth(160 * g_scale);
    ImGui::InputInt("points", &amount, 1000, 10000);
    amount = std::clamp(amount, 0, 1000000);
    ImGui::SameLine();
    int pt = g_points_request.load();
    if (pt == 1) {
        ImGui::TextUnformatted("Adding...");
    } else if (ImGui::Button("Add MVP points")) {
        g_points_amount = uint32_t(amount);
        g_points_request = 1;
    }
    if (pt == 2) ImGui::TextColored(ImVec4(0.4f, 0.9f, 0.4f, 1), "Added. Save your profile to keep them.");
    if (pt == 3) ImGui::TextColored(ImVec4(1, 0.6f, 0.3f, 1), "Sign in with a profile first, then try again.");
    ImGui::Separator();
    Help("EA's own debug menu, left in the game: cameras, replays, rendering, fielding and more, as its developers "
         "had it. Nothing in it was meant for players: it can break a game in progress, so try it in an exhibition "
         "game and don't save afterwards. Close this menu, then use the controller (the same button opens and "
         "closes it here).");
    int dm = g_debug_menu_request.load();
    if (dm == 1) {
        ImGui::TextUnformatted("Opening...");
    } else if (ImGui::Button("Open or close EA's debug menu")) {
        g_debug_menu_request = 1;
    }
    if (dm == 2) ImGui::TextColored(ImVec4(0.4f, 0.9f, 0.4f, 1), "Done. Close this menu (F10) to use it.");
    if (dm == 3) ImGui::TextColored(ImVec4(1, 0.6f, 0.3f, 1), "The game hasn't made its debug menu yet: try from a menu or a game.");
    ImGui::Separator();
    // the Standings Projector, rarely needed now that short seasons end by themselves: shown when asked for
    static bool projector = false;
    ImGui::Checkbox("Standings Projector", &projector);
    ImGui::SameLine();
    ImGui::TextDisabled("(for a dynasty stuck at the end of a short season)");
    if (projector) {
        ImGui::Indent();
        ShortSeason();
        ImGui::Unindent();
    }
}

// One setting's line in the settings file given a new value, as the Launcher writes it: the rest of the line (its
// comment) and every other line kept; a key not there yet goes before the first [section]. Not app::Save, which
// writes the whole file from memory (its comments gone, and TV 480p's stand-in mode in place of the file's own).
void SaveSetting(const char* key, const std::string& value) {
    std::filesystem::path p = app::ExeDir() / app::kGame.settings;
    std::vector<std::string> lines;
    {
        std::ifstream f(p);
        for (std::string l; std::getline(f, l);) {
            if (!l.empty() && l.back() == '\r') l.pop_back();
            lines.push_back(l);
        }
    }
    std::string k = key;
    bool done = false;
    for (auto& l : lines) {
        size_t a = l.find_first_not_of(" \t");
        if (a == std::string::npos || l.compare(a, k.size(), k) != 0) continue;
        size_t e = l.find_first_not_of(" \t", a + k.size());
        if (e == std::string::npos || l[e] != '=') continue;
        size_t c = l.find('#', e);  // (the values here are numbers and true/false: no # inside one)
        std::string rest = c == std::string::npos ? "" : "  " + l.substr(c);
        l = l.substr(0, a) + k + " = " + value + rest;
        done = true;
        break;
    }
    if (!done) {
        auto at = std::find_if(lines.begin(), lines.end(), [](const std::string& l) {
            size_t a = l.find_first_not_of(" \t");
            return a != std::string::npos && l[a] == '[';
        });
        lines.insert(at, k + " = " + value);
    }
    std::filesystem::path tmp = p;
    tmp += ".tmp";
    {
        std::ofstream f(tmp, std::ios::trunc);
        for (auto& l : lines) f << l << "\n";
        if (!f) {
            LOGR("tools: couldn't write %s", tmp.string().c_str());
            return;
        }
    }
    std::error_code ec;
    std::filesystem::rename(tmp, p, ec);
    if (ec) LOGR("tools: couldn't save %s (%s)", key, ec.message().c_str());
    else LOGR("tools: %s = %s saved", key, value.c_str());
}

bool SettingBox(const char* label, const char* key, bool* flag) {
    if (!ImGui::Checkbox(label, flag)) return false;
    ApplyDisplaySound();
    SaveSetting(key, *flag ? "true" : "false");
    return true;
}

// Display & Sound: the GameCube options, changed as the game runs and saved to the settings file
void DisplaySound() {
    Help("Changes take effect now and are saved, as the Launcher's Graphics and Audio pages would (one already "
         "open shows the old setting until it's opened again).");
    SettingBox("GameCube/PS2 view: the field 10% closer", "gamecube_camera", &g_gamecube_camera);
    SettingBox("GameCube bars: thin black bars above and below", "gamecube_bars",
               &g_gamecube_bars);
    SettingBox("Low res pixels: square pixels, at the Xbox's 480p or 720p", "sharp_pixels",
               &g_sharp_pixels);
    ImGui::Separator();
    static const char* kOutputs[] = {"Stereo (current)", "Stereo (improved)", "Surround 5.1 (test)"};
    static const uint32_t output_at_start = g_audio_output;
    int out = int(std::min<uint32_t>(g_audio_output, 2));
    ImGui::SetNextItemWidth(260 * g_scale);
    if (ImGui::Combo("Audio output", &out, kOutputs, 3)) {
        g_audio_output = uint32_t(out);
        ApplyDisplaySound();
        SaveSetting("audio_output", std::to_string(out));
    }
    if (g_audio_output == 2 && audio::g_channels != 6)
        Help(output_at_start == 2 ? "Windows' sound output isn't set to 5.1, so this plays as Stereo (improved)."
                                  : "Saved: Surround 5.1 starts the next time the game starts. Until then this plays as "
                                    "Stereo (improved).");
    SettingBox("GameCube loudness: louder, like the GameCube version", "gamecube_loudness", &g_gamecube_loudness);
    SettingBox("GameCube stereo: its slightly narrower stereo (not with Surround 5.1)", "gamecube_stereo", &g_gamecube_stereo);
    ImGui::Separator();
    static const char* kLights[] = {"Xbox (MVP 05 Default)", "GameCube", "PS2"};
    static uint32_t started = g_console_lighting;  // what this session's stadiums are lit with
    int pick = int(std::min<uint32_t>(g_console_lighting, 2));
    ImGui::SetNextItemWidth(260 * g_scale);
    if (ImGui::Combo("Stadium lighting", &pick, kLights, 3)) {
        g_console_lighting = uint32_t(pick);
        SaveSetting("console_lighting", std::to_string(pick));
    }
    Help(g_console_lighting != started
             ? "Saved: the stadium lighting changes the next time the game starts."
             : "The stadium lighting is set as the game starts: a change here takes effect the next time. The "
               "GameCube's and the PS2's need that disc added in Install.");
}

#ifndef XBE_UWP
// League News from the game: the Launcher beside MVP05.exe makes it for the newest dynasty or owner mode save and
// opens it in the browser (MVP05-Plus-Launcher.exe --league-news, no Launcher window). It reads the save on disk, so
// it's as of the last save.
void LeagueNewsButton() {
    static std::string note;
    Help("League News: your league as a website, made from your newest saved dynasty or owner mode (save first to "
         "see today's games). It opens in your browser.");
    if (ImGui::Button("Open League News")) {
        std::filesystem::path launcher = app::ExeDir() / "MVP05-Plus-Launcher.exe";
        std::wstring line = L"\"" + launcher.wstring() + L"\" --league-news --dir \"" + app::ExeDir().wstring() + L"\"";
        STARTUPINFOW si{sizeof(si)};
        PROCESS_INFORMATION pi{};
        if (std::filesystem::exists(launcher) &&
            CreateProcessW(launcher.c_str(), line.data(), nullptr, nullptr, FALSE, 0, nullptr,
                           app::ExeDir().c_str(), &si, &pi)) {
            CloseHandle(pi.hThread);
            CloseHandle(pi.hProcess);
            note = "Making it: it opens in your browser in a few seconds.";
            LOGR("tools: League News asked of the Launcher");
        } else {
            note = "MVP05-Plus-Launcher.exe isn't beside MVP05.exe, so League News can't be made from here.";
            LOGW("tools: League News: couldn't start %s", launcher.string().c_str());
        }
    }
    if (!note.empty()) {
        ImGui::SameLine();
        ImGui::TextDisabled("%s", note.c_str());
    }
    ImGui::Separator();
}
#endif

// Dynasty: EA's debug menu's Owner Bank Balance and Override Manager Rating, on the dynasty loaded
void Dynasty() {
#ifndef XBE_UWP
    LeagueNewsButton();
#endif
    // the Owner Mode bank balance: [[[profiles 0x657288] + 0x34] + 4] + 0x12B7C, a float of dollars (the game adds
    // each game's revenue to it, db_sec 0x450766)
    uint32_t a = Ptr(0x657288), b = a ? Ptr(a + 0x34) : 0, c = b ? Ptr(b + 4) : 0;
    uint32_t d0 = Ptr(0x658250);  // the dynasty object: none, no dynasty loaded
    Help("Owner Mode bank balance: your team's money in an Owner Mode dynasty.");
    if (!c) {
        ImGui::TextDisabled("Load an Owner Mode dynasty first.");
    } else {
        float bal = GetF(c + 0x12B7C);
        ImGui::Text("Now: $%.1f million", bal / 1e6f);
        static float want = 100.0f;
        ImGui::SetNextItemWidth(160 * g_scale);
        ImGui::InputFloat("million", &want, 10.0f, 100.0f, "%.1f");
        want = std::clamp(want, -1000.0f, 10000.0f);
        ImGui::SameLine();
        if (ImGui::Button("Set the balance")) SetF(c + 0x12B7C, want * 1e6f);
    }
    ImGui::Separator();
    // the payroll budget: the team's org_budget, read and set by the game thread through the game's accessors
    Help("Payroll budget: what your team may spend on salaries in a dynasty. The game sets it to 110% of your payroll "
         "when the dynasty starts and moves it each off-season with how the team did.");
    float now = g_budget_now.load();
    if (!d0 || now < 0) {
        ImGui::TextDisabled("Load a dynasty first.");
    } else {
        ImGui::Text("Now: $%.1f million", now / 1e6f);
        static float budget = 100.0f;
        ImGui::SetNextItemWidth(160 * g_scale);
        ImGui::InputFloat("million##budget", &budget, 1.0f, 10.0f, "%.1f");
        budget = std::clamp(budget, 0.1f, 1000.0f);
        ImGui::SameLine();
        if (ImGui::Button("Set the budget") && g_budget_request.load() == 0) {
            g_budget_want = budget * 1e6f;
            g_budget_request = 1;
        }
    }
    ImGui::Separator();
    // the front office's grade, worked out by the game thread (hooks.cpp RunToolRequests: 0x49B870)
    Help("Front office grade: how the front office rates your season so far, from F to A+, by your record against "
         "what your club is expected to do and the goals you've met. C- or lower brings a warning, F gets you "
         "fired, and the grade sets next spring's budget.");
    int grade = g_fo_grade.load();
    if (!d0 || grade < 0 || grade > 10) {
        ImGui::TextDisabled("Load a dynasty first (not Owner Mode).");
    } else {
        static const char* const kGrades[11] = {"F", "D", "C-", "C", "C+", "B-", "B", "B+", "A-", "A", "A+"};
        ImGui::Text("Grade: %s", kGrades[grade]);
        float change = g_fo_budget_change.load();
        if (grade == 0)
            ImGui::Text("At F: the front office fires you.");
        else
            ImGui::Text("Next spring's budget at this grade: %s$%.1f million", change < 0 ? "-" : "+",
                        std::fabs(change) / 1e6f);
    }
    ImGui::Separator();
    // the manager rating (job security): the dynasty object at 0x658250, +0x718 its override switch and +0x714 the
    // rating it then reports (0..1; the game's, db_sec 0x49B870, otherwise)
    uint32_t d = Ptr(0x658250);
    Help("Manager rating: how the owner rates you as manager, which decides whether you keep your job. Hold it at a "
         "value of your choice.");
    if (!d) {
        ImGui::TextDisabled("Load a dynasty first.");
    } else {
        bool hold = kernel::G<uint8_t>(d + 0x718) != 0;
        float r = GetF(d + 0x714) * 100.0f;
        if (ImGui::Checkbox("Hold my manager rating at", &hold)) kernel::G<uint8_t>(d + 0x718) = hold ? 1 : 0;
        ImGui::SameLine();
        ImGui::SetNextItemWidth(200 * g_scale);
        if (ImGui::SliderFloat("##rating", &r, 5.0f, 100.0f, "%.0f%%")) SetF(d + 0x714, r / 100.0f);
        Help("It lasts until the game is closed.");
    }
}

void StartCapture() {
    if (g_capturing.exchange(true)) return;
    {
        std::lock_guard l(g_capture_lock);
        g_capture_note = "Saving a memory capture...";
    }
    std::thread([] {
        std::string path = dbtools::Capture();
        std::string note = path.empty() ? "The memory capture couldn't be written." : "Memory capture saved: " + path;
        LOGR("%s", note.c_str());
        logx::Flush();
        {
            std::lock_guard l(g_capture_lock);
            g_capture_note = note;
        }
        g_capturing = false;
    }).detach();
}

bool Held(int vk) { return app::KeyHeld(vk); }

}  // namespace

bool Open() { return g_open; }

bool Message(void*, uint32_t msg, uintptr_t wp, intptr_t lp, intptr_t* result) {
    if (msg != kWmKeyDown && msg != kWmSysKeyDown) return false;
    bool repeated = (lp & (1LL << 30)) != 0;
    if (wp == kVkF10 || (wp == kVkEscape && g_open)) {
        if (!repeated) g_toggle = true;
        *result = 0;
        return true;
    }
    if (wp == kVkF9 && Held(kVkControl) && Held(kVkShift)) {
        if (!repeated) StartCapture();
        *result = 0;
        return true;
    }
    return false;
}

void Ui(double) {
    savenotice::Draw();
    if (g_toggle.exchange(false)) Toggle();
    if (!g_open) return;
    FeedPad();
    ImGuiIO& io = ImGui::GetIO();
    // sized for the screen: as big on a 4K screen as on a 720p one
    float s = std::clamp(io.DisplaySize.y / 900.0f, 1.0f, 4.0f);
    g_scale = s;
    const ImGuiStyle& st = ImGui::GetStyle();
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(st.WindowPadding.x * s, st.WindowPadding.y * s));
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(st.FramePadding.x * s, st.FramePadding.y * s));
    ImGui::PushStyleVar(ImGuiStyleVar_ItemSpacing, ImVec2(st.ItemSpacing.x * s, st.ItemSpacing.y * s));
    ImGui::PushStyleVar(ImGuiStyleVar_ItemInnerSpacing, ImVec2(st.ItemInnerSpacing.x * s, st.ItemInnerSpacing.y * s));
    ImGui::PushStyleVar(ImGuiStyleVar_CellPadding, ImVec2(st.CellPadding.x * s, st.CellPadding.y * s));
    ImGui::SetNextWindowPos(ImVec2(io.DisplaySize.x * 0.5f, io.DisplaySize.y * 0.5f), ImGuiCond_Always,
                            ImVec2(0.5f, 0.5f));  // centred as it grows, so it stays on the screen
    ImGui::SetNextWindowSize(ImVec2(620 * s, 0), ImGuiCond_Always);
    // kept in front (for the controller), but not while one of its dropdowns is open: focusing it closes them
    if (g_focus.exchange(false) || !ImGui::IsPopupOpen("", ImGuiPopupFlags_AnyPopupId | ImGuiPopupFlags_AnyPopupLevel))
        ImGui::SetNextWindowFocus();
    bool open = true;
    if (ImGui::Begin("MVP05-Plus Tools", &open, ImGuiWindowFlags_NoCollapse | ImGuiWindowFlags_AlwaysAutoResize)) {
        ImGui::SetWindowFontScale(s);
        Help("F10 or Esc closes this, or hold Back + Start (Z + Start on a GameCube controller) for a second. The game "
             "gets no controller input while it's open.");
        {
            std::lock_guard l(g_capture_lock);
            if (!g_capture_note.empty()) Help(g_capture_note.c_str());
        }
        if (ImGui::BeginTabBar("tools")) {
            static const struct { const char* name; void (*draw)(); } kTabs[] = {
                {"Team Changer", TeamChanger}, {"Playoffs Editor", PlayoffsCreator}, {"Dynasty", Dynasty},
                {"Display & Sound", DisplaySound}, {"Extras", Extras}};
            const int count = int(std::size(kTabs)), want = g_turn ? std::clamp(g_tab + g_turn, 0, count - 1) : -1;
            for (int i = 0; i < count; i++)
                if (ImGui::BeginTabItem(kTabs[i].name, nullptr, i == want ? ImGuiTabItemFlags_SetSelected : 0)) {
                    g_tab = i;
                    kTabs[i].draw();
                    ImGui::EndTabItem();
                }
            ImGui::EndTabBar();
        }
    }
    ImGui::End();
    ImGui::PopStyleVar(5);
    if (!open) Toggle();
}

void Pad(int port, input::Pad& p) {
    using clock = std::chrono::steady_clock;
    static clock::time_point held[4];
    static bool fired[4] = {};
    if (port < 0 || port > 3) return;
    // either controller on this port: an Xbox one's Back + Start, or (a GameCube one has no Back) Z + Start.
    // Both are checked, since a GameCube adapter can share a port with an Xbox controller
    using G = input::GameCube;
    bool combo = p.connected && ((p.buttons & (kStart | kBack)) == (kStart | kBack) ||
                                 (p.gc.present && (p.gc.buttons & (G::Start | G::Z)) == (G::Start | G::Z)));
    if (!combo) {
        held[port] = {};
        fired[port] = false;
    } else if (held[port] == clock::time_point{}) {
        held[port] = clock::now();
    } else if (!fired[port] && clock::now() - held[port] >= kHold) {
        fired[port] = true;
        g_toggle = true;
    }
    if (!g_open && !combo) return;
    {
        std::lock_guard lock(g_pad_lock);
        Seen& s = g_ports[port];
        s = {};
        if (g_open && p.connected && !combo) {
            s.buttons = p.buttons;
            std::memcpy(s.analog, p.analog, sizeof s.analog);
            s.lx = p.lx;
            s.ly = p.ly;
            // a GameCube controller on the adapter: its own report, as an Xbox controller's for the menu (d-pad and
            // stick move, A presses, B goes back, L / R switch tabs)
            if (p.gc.present) {
                const auto& g = p.gc;
                s.buttons |= (g.buttons & G::Up ? 1 : 0) | (g.buttons & G::Down ? 2 : 0) |
                             (g.buttons & G::Left ? 4 : 0) | (g.buttons & G::Right ? 8 : 0);
                auto press = [](uint8_t& v, bool on) { v = std::max<uint8_t>(v, on ? 255 : 0); };
                press(s.analog[0], g.buttons & G::A);
                press(s.analog[1], g.buttons & G::B);
                press(s.analog[6], (g.buttons & G::LClick) || g.l > 200);
                press(s.analog[7], (g.buttons & G::RClick) || g.r > 200);
                if (std::abs(g.lx) > std::abs(s.lx)) s.lx = g.lx;
                if (std::abs(g.ly) > std::abs(s.ly)) s.ly = g.ly;
            }
        }
    }
    // the game sees an idle controller while the menu is open, and while the combo is held (no pause menu)
    bool connected = p.connected;
    p = input::Pad{};
    p.connected = connected;
}

}  // namespace tools
