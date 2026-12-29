// the settings file beside the exe
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include <algorithm>
#include <atomic>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include <toml++/toml.hpp>

#include "app/app.h"
#include "core/log.h"
#include "mvp05/graphics.h"

namespace app {

namespace {

const char* kModes[] = {"fullscreen", "borderless", "windowed"};

std::filesystem::path File() { return ExeDir() / kGame.settings; }

}  // namespace

Settings& Get() {
    static Settings s;
    return s;
}

void Load() {
    Settings& s = Get();
    toml::table t;
    std::ifstream in(File());
    if (!in) return;
    std::vector<std::string> lines;
    for (std::string line; std::getline(in, line);) lines.push_back(line);
    // a line that can't be read is left out and the rest read again, so one bad line doesn't lose every setting
    for (int tries = 0;; tries++) {
        std::string text;
        for (const std::string& line : lines) text += line + "\n";
        try {
            t = toml::parse(text);
            break;
        } catch (const toml::parse_error& e) {
            size_t n = e.source().begin.line;
            if (tries >= 50 || n < 1 || n > lines.size() || lines[n - 1].empty()) {
                LOGR("Settings: the file can't be read (line %zu); the defaults are used", n);
                return;
            }
            LOGR("Settings: line %zu can't be read and is left out: %s", n, lines[n - 1].c_str());
            lines[n - 1].clear();
        } catch (...) {
            return;
        }
    }
    std::string mode = t["display_mode"].value_or(std::string(kModes[uint32_t(s.display_mode)]));
    for (uint32_t i = 0; i < 3; i++)
        if (mode == kModes[i]) s.display_mode = DisplayMode(i);
    s.width = t["width"].value_or(s.width);
    s.height = t["height"].value_or(s.height);
    auto& graphics = mvp05::graphics;
    graphics.ultrawide = t["ultrawide"].value_or(graphics.ultrawide);
    s.faster_rendering = t["faster_rendering"].value_or(s.faster_rendering);
    graphics.aa = mvp05::Choice(t["anti_aliasing"].value_or(""), mvp05::kAA, graphics.aa);
    graphics.fsr = mvp05::Choice(t["fsr1"].value_or(""), mvp05::kFsr1, graphics.fsr);
    s.render_percent = t["render_percent"].value_or(s.render_percent);
    s.fps_cap = t["fps_cap"].value_or(s.fps_cap);
    s.vsync = t["vsync"].value_or(s.vsync);
    s.low_latency = t["low_latency"].value_or(s.low_latency);
    s.xbox_720p = t["xbox_720p"].value_or(s.xbox_720p);
    s.tv_480p = t["tv_480p"].value_or(s.tv_480p);
    if (s.tv_480p) {  // (in memory only: the file keeps its own mode for when this is off again)
        s.display_mode = DisplayMode::Fullscreen;
        s.width = 720;
        s.height = 480;
        s.xbox_720p = false;
    }
    s.aniso = t["anisotropic_filtering"].value_or(s.aniso);
    s.join_ip = t["join_ip"].value_or(s.join_ip);
    if (const toml::table* keys = t["keyboard"].as_table()) {
        s.keyboard.clear();
        for (auto&& [control, value] : *keys)
            s.keyboard.emplace_back(std::string(control.str()), value.value_or(std::string()));
    }
    for (const Option& o : kGame.options) {
        if (o.flag) *o.flag = t[o.key].value_or(*o.flag);
        else *o.value = t[o.key].value_or(*o.value);
    }
    if (kGame.load) kGame.load(&t);
}

namespace {

toml::table Table() {
    const Settings& s = Get();
    toml::table t{{"display_mode", kModes[uint32_t(s.display_mode)]},
                  {"width", int64_t(s.width)},
                  {"height", int64_t(s.height)},
                  {"ultrawide", mvp05::graphics.ultrawide},
                  {"faster_rendering", s.faster_rendering},
                  {"anti_aliasing", mvp05::kAA[int(mvp05::graphics.aa)]},
                  {"fsr1", mvp05::kFsr1[int(mvp05::graphics.fsr)]},
                  {"render_percent", int64_t(s.render_percent)},
                  {"fps_cap", int64_t(s.fps_cap)},
                  {"vsync", s.vsync},
                  {"low_latency", s.low_latency},
                  {"xbox_720p", s.xbox_720p},
                  {"tv_480p", s.tv_480p},
                  {"anisotropic_filtering", int64_t(s.aniso)},
                  {"join_ip", s.join_ip}};
    for (const Option& o : kGame.options) {
        if (o.flag) t.insert(o.key, *o.flag);
        else t.insert(o.key, int64_t(*o.value));
    }
    if (kGame.save) kGame.save(&t);
    if (!s.keyboard.empty()) {
        toml::table keys;
        for (const auto& [control, value] : s.keyboard) keys.insert(control, value);
        t.insert("keyboard", std::move(keys));
    }
    return t;
}

}  // namespace

void Save() {
    std::ofstream f(File());
    f << Table() << "\n";
}

void LogSettings() {
    std::ostringstream text;
    text << Table();
    std::istringstream lines(text.str());
    LOGR("Settings:");
    for (std::string line; std::getline(lines, line);)
        if (!line.empty()) LOGR("  %s", line.c_str());
}

Mode Desktop() {
#ifdef XBE_UWP  // the Xbox: its screen is the app's window
    return WindowSize();
#else
    HMONITOR mon = MonitorFromWindow(static_cast<HWND>(Window()), MONITOR_DEFAULTTOPRIMARY);
    MONITORINFOEXW mi{};
    mi.cbSize = sizeof(mi);
    DEVMODEW dm{};
    dm.dmSize = sizeof(dm);
    if (GetMonitorInfoW(mon, &mi) && EnumDisplaySettingsW(mi.szDevice, ENUM_REGISTRY_SETTINGS, &dm))
        return {dm.dmPelsWidth, dm.dmPelsHeight};
    return {uint32_t(GetSystemMetrics(SM_CXSCREEN)), uint32_t(GetSystemMetrics(SM_CYSCREEN))};
#endif
}

Mode Output() {
    const Settings& s = Get();
    if (s.width && s.height) return {s.width, s.height};
    return Desktop();
}

bool Widescreen() {
    // asked per frame and per HUD quad: the desktop mode lookup only runs when the resolution setting changes
    static std::atomic<uint64_t> key{~0ull};
    static std::atomic<bool> wide{true};
    const Settings& s = Get();
    uint64_t k = uint64_t(s.width) << 32 | s.height;
    if (key.exchange(k) != k) {
        Mode m = Output();
        wide = !s.tv_480p && m.width * 2 >= m.height * 3;  // 3:2 or wider (720x480 is the 4:3 game, squeezed)
    }
    return wide;
}

float RenderScale(uint32_t guest_height) {
    float h = Output().height * (Get().render_percent / 100.0f);
    return guest_height ? std::max(h / guest_height, 0.1f) : 1.0f;
}

}  // namespace app
