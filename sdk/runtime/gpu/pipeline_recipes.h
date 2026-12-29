#pragma once
#include <array>
#include "gpu/shaders.h"

namespace gpu {

struct PsoKey {
    uint64_t vs;
    uint64_t ps;
    uint32_t regs;
    uint32_t topo;
    uint32_t has_rt;
    uint32_t has_ds;
    uint32_t elements[16];  // per register: DXGI format, buffer << 8, offset << 16
    uint32_t blend;
    uint32_t src;
    uint32_t dst;
    uint32_t op;
    uint32_t wmask;
    uint32_t zen;
    uint32_t zwrite;
    uint32_t zfunc;
    uint32_t sten;
    uint32_t sfunc;
    uint32_t smask;
    uint32_t swmask;
    uint32_t sfail;
    uint32_t szfail;
    uint32_t spass;
    uint32_t cull;
    uint32_t ccw;
    uint32_t fill;
    int32_t zbias;
    float zslope;
    uint32_t rtfmt;
    uint32_t reserved;  // explicit zero in place of tail padding, as we hash the whole key
};

namespace recipes {

// These combinations come from MVP draws during menus, stadium entry and play.
// Keep only offsets and draw state here. The programs come from the player's
// files after both file revisions have been checked.
struct Vertex {
    bool from_xbe;
    uint32_t offset, bytes, registers, decode;
    bool quad;
};
inline constexpr Vertex kVertices[] = {
    {false, 0x624, 128, 0x7, 0x0, false},
    {false, 0x8d4, 144, 0x7, 0x0, false},
    {false, 0x8d4, 144, 0x7, 0x0, true},
    {false, 0x8d4, 144, 0xf, 0x4000, false},
    {false, 0x1944, 144, 0x7, 0x0, false},
    {false, 0x1944, 144, 0x7, 0x0, true},
    {false, 0x2c84, 144, 0x3, 0x0, false},
    {false, 0x30e4, 352, 0x7, 0x0, false},
    {false, 0x3b64, 416, 0xf, 0x4000, false},
    {false, 0x4364, 560, 0x3f, 0x0, false},
    {false, 0x4d94, 544, 0x1f, 0x0, false},
    {false, 0x5834, 608, 0x1f, 0x0, false},
    {false, 0x6044, 144, 0x7, 0x0, false},
    {false, 0x6ce4, 128, 0x1, 0x0, false},
    {false, 0x7184, 192, 0x3, 0x0, false},
    {false, 0x7354, 208, 0x3, 0x40, false},
    {true, 0x636234, 144, 0x209, 0x0, false},
    {true, 0x6363cc, 128, 0x9, 0x0, false},
    {true, 0x63790c, 48, 0x209, 0x0, false},
    {true, 0x63790c, 48, 0x209, 0x0, true},
};

struct Pixel {
    uint32_t offset;
    gpu::TexInfo first;
    bool second, quad;
};
inline constexpr Pixel kPixels[] = {
    {0x194, {0, 0, 0, 0}, false, false},
    {0x6b4, {1, 0, 0, 0}, false, false},
    {0x6b4, {1, 0, 0, 0}, false, true},
    {0x6b4, {1, 0, 0, 0}, true, true},
    {0x6b4, {1, 1, 0, 0}, false, false},
    {0x6b4, {1, 1, 0, 4}, false, false},
    {0x12a4, {1, 0, 0, 0}, false, false},
    {0x12a4, {1, 0, 0, 0}, false, true},
    {0x12a4, {1, 0, 0, 0}, true, true},
    {0x19e4, {1, 0, 0, 0}, false, false},
    {0x19e4, {1, 0, 0, 0}, false, true},
    {0x19e4, {1, 0, 0, 0}, true, true},
    {0x19e4, {1, 1, 0, 0}, false, false},
    {0x4054, {1, 0, 0, 0}, true, false},
    {0x5514, {1, 0, 0, 0}, true, false},
};

// Each input is packed exactly as in gpu::PsoKey.
inline constexpr uint32_t kLayouts[][16] = {
    {0x2, 0, 0, 0x100002, 0, 0, 0, 0, 0, 0x200002},
    {0x2, 0, 0, 0x100057},
    {0x2, 0x100002},
    {0x2, 0x100002, 0x200002},
    {0x2, 0x100002, 0x200002, 0x300002, 0x400002},
    {0x2, 0x100002, 0x200002, 0x300002, 0x400002, 0x500002},
    {0x6},
    {0x6, 0, 0, 0xc0057, 0, 0, 0, 0, 0, 0x100010},
    {0x6, 0x110, 0x257},
    {0x6, 0x110, 0x257, 0x32a},
    {0x6, 0x12a},
};

inline constexpr gpu::PsoKey kOutputs[] = {
    {.wmask = 7},
    {.blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006, .wmask = 7},
    {.has_ds = 1, .wmask = 7, .zen = 1, .zwrite = 1, .zfunc = 0x203},
    {.has_ds = 1, .wmask = 7, .zen = 1, .zwrite = 1, .zfunc = 0x203,
     .sten = 1, .sfunc = 0x207, .smask = 1, .swmask = 0xff, .sfail = 0x1e00,
     .szfail = 0x1e00},
    {.has_ds = 1, .wmask = 7, .zen = 1, .zwrite = 1, .zfunc = 0x203,
     .sten = 1, .sfunc = 0x207, .smask = 0xff, .swmask = 0xff, .sfail = 0x1e00,
     .szfail = 0x1e00},
    {.has_ds = 1, .wmask = 15, .zen = 1, .zfunc = 0x203},
    {.has_ds = 1, .wmask = 15, .zen = 1, .zwrite = 1, .zfunc = 0x203},
    {.has_ds = 1, .wmask = 15, .zen = 1, .zwrite = 1, .zfunc = 0x203,
     .sten = 1, .sfunc = 0x207, .smask = 1, .swmask = 0xff, .sfail = 0x1e00,
     .szfail = 0x1e00},
    {.has_ds = 1, .wmask = 15, .zen = 1, .zwrite = 1, .zfunc = 0x203,
     .sten = 1, .sfunc = 0x207, .smask = 0xff, .swmask = 0xff, .sfail = 0x1e00,
     .szfail = 0x1e00},
    {.has_ds = 1, .blend = 1, .src = 1, .dst = 1, .op = 0x800b,
     .wmask = 7, .zen = 1, .zwrite = 1, .zfunc = 0x203},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 1, .op = 0x8006,
     .wmask = 7, .zen = 1, .zfunc = 0x203},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 1, .op = 0x8006,
     .wmask = 7, .zen = 1, .zwrite = 1, .zfunc = 0x207, .sten = 1,
     .sfunc = 0x207, .smask = 1, .swmask = 0xff, .sfail = 0x1e00, .szfail = 0x1e00},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 1, .op = 0x8006,
     .wmask = 7, .zen = 1, .zwrite = 1, .zfunc = 0x207, .sten = 1,
     .sfunc = 0x207, .smask = 0xff, .swmask = 0xff, .sfail = 0x1e00, .szfail = 0x1e00},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 1, .op = 0x8006,
     .wmask = 15, .zen = 1, .zfunc = 0x203},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 1, .op = 0x8006,
     .wmask = 15, .zen = 1, .zwrite = 1, .zfunc = 0x207, .sten = 1,
     .sfunc = 0x207, .smask = 1, .swmask = 0xff, .sfail = 0x1e00, .szfail = 0x1e00},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 1, .op = 0x8006,
     .wmask = 15, .zen = 1, .zwrite = 1, .zfunc = 0x207, .sten = 1,
     .sfunc = 0x207, .smask = 0xff, .swmask = 0xff, .sfail = 0x1e00, .szfail = 0x1e00},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 7, .zen = 1, .zfunc = 0x203},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 7, .zen = 1, .zfunc = 0x207, .sten = 1, .sfunc = 0x207,
     .smask = 1, .swmask = 0xff, .sfail = 0x1e00, .szfail = 0x1e00},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 7, .zen = 1, .zwrite = 1, .zfunc = 0x201},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 7, .zen = 1, .zwrite = 1, .zfunc = 0x201, .sten = 1,
     .sfunc = 0x207, .smask = 1, .swmask = 0xff, .sfail = 0x1e00, .szfail = 0x1e00},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 7, .zen = 1, .zwrite = 1, .zfunc = 0x203},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 7, .zen = 1, .zwrite = 1, .zfunc = 0x203, .sten = 1,
     .sfunc = 0x205, .smask = 1, .swmask = 1, .sfail = 0x1e00, .szfail = 0x1e00,
     .spass = 0x1e01},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 7, .zen = 1, .zwrite = 1, .zfunc = 0x207, .sten = 1,
     .sfunc = 0x207, .smask = 1, .swmask = 0xff, .sfail = 0x1e00, .szfail = 0x1e00},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 7, .zen = 1, .zwrite = 1, .zfunc = 0x207, .sten = 1,
     .sfunc = 0x207, .smask = 0xff, .swmask = 0xff, .sfail = 0x1e00, .szfail = 0x1e00},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 15, .zen = 1, .zfunc = 0x203},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 15, .zen = 1, .zfunc = 0x207, .sten = 1, .sfunc = 0x207,
     .smask = 0xff, .swmask = 0xff, .sfail = 0x1e00, .szfail = 0x1e00},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 15, .zen = 1, .zwrite = 1, .zfunc = 0x203},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 15, .zen = 1, .zwrite = 1, .zfunc = 0x203, .sten = 1,
     .sfunc = 0x205, .smask = 1, .swmask = 1, .sfail = 0x1e00, .szfail = 0x1e00,
     .spass = 0x1e01},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 15, .zen = 1, .zwrite = 1, .zfunc = 0x207, .sten = 1,
     .sfunc = 0x207, .smask = 1, .swmask = 0xff, .sfail = 0x1e00, .szfail = 0x1e00},
    {.has_ds = 1, .blend = 1, .src = 0x302, .dst = 0x303, .op = 0x8006,
     .wmask = 15, .zen = 1, .zwrite = 1, .zfunc = 0x207, .sten = 1,
     .sfunc = 0x207, .smask = 0xff, .swmask = 0xff, .sfail = 0x1e00, .szfail = 0x1e00},
};

struct Draw { unsigned vertex, pixel, layout, output; };
inline constexpr Draw kDraws[] = {
    {0, 1, 8, 1},
    {0, 1, 8, 16},
    {0, 1, 8, 24},
    {0, 4, 8, 16},
    {1, 6, 8, 16},
    {1, 6, 8, 24},
    {1, 6, 8, 2},
    {1, 6, 8, 3},
    {1, 6, 8, 4},
    {1, 6, 8, 6},
    {1, 6, 8, 7},
    {1, 6, 8, 8},
    {1, 6, 8, 22},
    {1, 6, 8, 23},
    {1, 6, 8, 28},
    {1, 6, 8, 29},
    {1, 9, 8, 3},
    {2, 7, 8, 22},
    {2, 7, 8, 23},
    {2, 7, 8, 28},
    {2, 7, 8, 29},
    {2, 8, 8, 22},
    {3, 6, 9, 10},
    {3, 6, 9, 13},
    {4, 9, 8, 16},
    {4, 9, 8, 20},
    {4, 9, 8, 22},
    {4, 9, 8, 23},
    {4, 9, 8, 24},
    {4, 9, 8, 26},
    {4, 9, 8, 28},
    {4, 9, 8, 29},
    {4, 9, 8, 2},
    {4, 9, 8, 6},
    {4, 9, 8, 11},
    {4, 9, 8, 12},
    {4, 9, 8, 14},
    {4, 9, 8, 15},
    {5, 10, 8, 22},
    {5, 10, 8, 23},
    {5, 10, 8, 28},
    {5, 10, 8, 29},
    {5, 11, 8, 22},
    {6, 9, 2, 2},
    {6, 9, 2, 6},
    {7, 9, 3, 20},
    {7, 9, 3, 26},
    {8, 6, 9, 20},
    {8, 6, 9, 26},
    {9, 13, 5, 20},
    {9, 13, 5, 26},
    {10, 6, 4, 20},
    {10, 6, 4, 26},
    {11, 14, 4, 20},
    {11, 14, 4, 26},
    {12, 9, 8, 2},
    {12, 12, 8, 2},
    {12, 12, 8, 6},
    {13, 0, 6, 21},
    {14, 0, 2, 20},
    {14, 0, 2, 21},
    {14, 0, 2, 27},
    {15, 1, 10, 9},
    {16, 4, 7, 5},
    {16, 4, 7, 0},
    {16, 5, 7, 0},
    {17, 0, 1, 18},
    {17, 0, 1, 19},
    {18, 1, 0, 1},
    {18, 1, 0, 17},
    {18, 1, 0, 25},
    {19, 2, 0, 1},
    {19, 2, 0, 17},
    {19, 2, 0, 25},
    {19, 3, 0, 1},
    {19, 3, 0, 17},
};

// Keep the tables in sync when a new draw is added. The input layout
// must supply exactly the vertex registers that the shader expects.
static_assert([] {
    for (const auto& draw : kDraws) {
        if (draw.vertex >= std::size(kVertices) || draw.pixel >= std::size(kPixels) ||
            draw.layout >= std::size(kLayouts) || draw.output >= std::size(kOutputs)) return false;
        const auto& v = kVertices[draw.vertex];
        if (v.quad != kPixels[draw.pixel].quad) return false;
        for (unsigned i = 0; i < 16; ++i)
            if (bool((v.registers >> i) & 1) != bool(kLayouts[draw.layout][i])) return false;
    }
    return true;
}());

struct Inputs {
    std::array<std::shared_ptr<VertexShader>, std::size(kVertices)> vertices;
    std::array<PixelKey, std::size(kPixels)> pixels;
};

// Owned by the game loader. No references to guest memory survive startup.
const Inputs* PreparedInputs();

}  // namespace recipes
}  // namespace gpu
