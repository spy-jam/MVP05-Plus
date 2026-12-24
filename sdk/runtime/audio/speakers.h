#pragma once
// A voice channel's levels on the six speakers (front left, front right, centre, sub, back left, back right: the
// order of the Xbox's mix bins 0-5 and of a 5.1 frame).
#include <algorithm>
#include <cstdint>

namespace audio {

constexpr float kFold = 0.70710678f;  // 3 dB down: the centre and the back speakers folded into stereo

// the speaker of a mix bin: 0-5 their own; 6-9 (a 3D sound's front and back crosstalk) the front and back pairs, used
// only by a voice with none of 0-5; -1 the effect sends
inline int SpeakerOfBin(uint32_t bin, bool main_bins) {
    if (bin < 6) return int(bin);
    if (bin < 10 && !main_bins) return bin < 8 ? int(bin - 6) : int(bin - 4);
    return -1;
}

// one channel's six levels as two
inline void FoldToStereo(const float s[6], float& left, float& right) {
    left = s[0] + kFold * (s[2] + s[4]);
    right = s[1] + kFold * (s[2] + s[5]);
}

// the 6 (source) to n (device) levels, out[source + 6 * device]; false if n speakers aren't enough for surround
inline bool SurroundMatrix(uint32_t n, float* out) {
    if (n != 4 && n < 6) return false;
    std::fill(out, out + 6 * n, 0.0f);
    if (n == 4) {  // front and back pairs: the centre into the front
        out[0 + 6 * 0] = out[1 + 6 * 1] = out[4 + 6 * 2] = out[5 + 6 * 3] = 1.0f;
        out[2 + 6 * 0] = out[2 + 6 * 1] = kFold;
        return true;
    }
    for (uint32_t i = 0; i < 6; i++) out[i + 6 * i] = 1.0f;  // (5.1, and 7.1: its first six are the same)
    return true;
}

}  // namespace audio
