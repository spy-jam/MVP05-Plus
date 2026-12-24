#pragma once
#include <atomic>
#include <cstdint>
#include <functional>

namespace audio {

constexpr uint32_t kRate = 48000;

// the whole mix's gain (1: as the Xbox plays it); above 1, the loudest parts are rounded off rather than clipped
inline std::atomic<float> g_output_gain{1.0f};
// the stereo width (1: as the Xbox mixes it; below 1, the difference between left and right is turned down)
inline std::atomic<float> g_output_width{1.0f};

// what the mix comes out as. A game may pan each sound across five speakers (front left, right and centre, back left
// and right): surround sends each to its own, stereo folds them into two
enum : uint32_t {
    kStereoLoudest = 0,  // each side gets the loudest of its speakers, the others left out
    kStereoSum = 1,      // each side gets all of its speakers added up, the centre and the back 3 dB down
    kSurround = 2,       // 5.1, asked for before the output starts; without the speakers for it, kStereoSum
};
inline std::atomic<uint32_t> g_output{kStereoLoudest};
// set by StartOutput before its first render: the channels of a frame, 2 or 6 (front left, front right, centre, sub,
// back left, back right), and how many the output device has (0 not known)
inline std::atomic<uint32_t> g_channels{2}, g_device_channels{0};

// the platform output pulls interleaved float frames of g_channels from render
void StartOutput(std::function<void(float* out, uint32_t frames)> render);
// Bounded: a guest mixer lock may be held by a faulted thread.
void StopOutput();

}  // namespace audio
