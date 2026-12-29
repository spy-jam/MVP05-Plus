#pragma once
#include <array>
#include <cmath>
#include <cstdint>

namespace gpu { struct Target; }

namespace mvp05 {

// The retail world shader writes clip XYZW from constants 0..3. A matching
// set of depth-writing draws identifies the field. Reject menus, inset
// cameras, unrelated render targets and inconsistent projection matrices.
struct WorldCamera {
    static constexpr uint64_t kWorld = 0x7b9f80e989b4967dull;
    static constexpr uint64_t kOverlay = 0xea67bbdf279f8f34ull;
    const gpu::Target* color = nullptr;
    const gpu::Target* depth = nullptr;
    float x{}, y{}, z{}, offset{};
    unsigned votes{};
    bool mixed{}, captured{}, transition{};

    bool Different(const WorldCamera& other) const {
        return std::abs(x - other.x) > .01f || std::abs(y - other.y) > .01f ||
               std::abs(z - other.z) > 1.e-5f || std::abs(offset - other.offset) > .1f;
    }

    void Observe(const gpu::Target* rt, const gpu::Target* ds, const std::array<std::array<float, 4>, 192>& m) {
        if (captured || mixed) return;
        auto dot = [](const auto& u, const auto& v) {
            return u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
        };
        const float ww = dot(m[3], m[3]);
        if (!(ww > 1.e-8f)) return;
        // Fit clip Z = z * clip W + offset. Use the projection to reject
        // menus and camera changes without modifying the game's matrices.
        const float a = dot(m[2], m[3]) / ww;
        WorldCamera current{rt, ds, std::sqrt(dot(m[0], m[0]) / ww), std::sqrt(dot(m[1], m[1]) / ww),
                            a, m[2][3] - a * m[3][3]};
        if (!(current.x > .1f && current.x < 30 && current.y > .1f && current.y < 30 &&
              a >= 1 && a < 1.1f && current.offset < -.01f && current.offset > -1000)) return;
        for (int j = 0; j < 3; ++j)
            if (std::abs(m[2][j] - a * m[3][j]) > 1.e-4f * std::sqrt(ww)) return;
        if (votes && (color != rt || depth != ds || Different(current))) {
            mixed = true;
            return;
        }
        if (!votes) *this = current;
        ++votes;
    }

    bool Ready(const gpu::Target* rt, const gpu::Target* ds) const {
        return !mixed && !captured && votes >= 12 && rt == color && ds == depth;
    }
};
}  // namespace mvp05
