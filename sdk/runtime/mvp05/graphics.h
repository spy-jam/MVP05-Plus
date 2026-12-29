#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <string_view>

namespace mvp05 {

// Read once at startup. The game and render worker must agree on the
// guest's aspect ratio for the lifetime of the device.
enum class AntiAliasing { Off, Fxaa, Smaa, High, Ultra };
enum class Fsr1 { Off, Quality, Balanced, Performance };

inline constexpr const char* kAA[] = {"off", "low", "medium", "high", "ultra"};
inline constexpr const char* kFsr1[] = {"off", "quality", "balanced", "performance"};

template<class T, size_t N>
T Choice(std::string_view name, const char* const (&names)[N], T fallback) {
    for (size_t i = 0; i < N; ++i)
        if (name == names[i]) return static_cast<T>(i);
    return fallback;
}

struct GraphicsOptions {
    // everything off unless it's turned on: the picture is then drawn as it was without any of this
    bool ultrawide = false;
    AntiAliasing aa = AntiAliasing::Off;
    Fsr1 fsr = Fsr1::Off;

    bool Supersamples() const { return fsr == Fsr1::Off && (aa == AntiAliasing::High || aa == AntiAliasing::Ultra); }
    bool OwnScale() const { return fsr != Fsr1::Off || Supersamples(); }  // (else render_percent alone)
    bool Any() const { return ultrawide || aa != AntiAliasing::Off || fsr != Fsr1::Off; }

    AntiAliasing EffectiveAA() const {
        // Keep the saved supersampling choice for when upscaling is off.
        if (fsr != Fsr1::Off && (aa == AntiAliasing::High || aa == AntiAliasing::Ultra))
            return AntiAliasing::Smaa;
        return aa;
    }

    uint32_t SourceHeight(uint32_t output, uint32_t requested) const {
        if (fsr == Fsr1::Off) {
            const unsigned minimum = aa == AntiAliasing::Ultra ? 200 : aa == AntiAliasing::High ? 150 : 25;
            return std::max(1u, uint32_t(std::lround(output * std::clamp(requested, minimum, 200u) / 100.f)));
        }
        // Keep the original 720 lines in Quality on small displays. Larger
        // outputs can benefit from rasterizing the game's geometry above 720p.
        const float factor = fsr == Fsr1::Quality ? 1.5f : fsr == Fsr1::Balanced ? 1.7f : 2.f;
        const uint32_t floor = fsr == Fsr1::Quality ? std::min(output, 720u) : 1u;
        return std::max(floor, uint32_t(std::lround(output / factor)));
    }
};

inline GraphicsOptions graphics;
}  // namespace mvp05
