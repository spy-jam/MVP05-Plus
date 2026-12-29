// the mixer pulled every 10 ms by the clock, its output dropped, or written to the file WAVE names (stereo floats, 48 kHz)
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <thread>
#include <vector>

#include "audio/audio.h"

namespace audio {

void StartOutput(std::function<void(float*, uint32_t)> render) {
    std::thread([render] {
        std::vector<float> b(kRate / 100 * 2);
        const char* path = std::getenv("WAVE");
        FILE* out = path ? std::fopen(path, "wb") : nullptr;
        for (;;) {
            render(b.data(), kRate / 100);
            if (out) std::fwrite(b.data(), sizeof(float), b.size(), out), std::fflush(out);
            std::this_thread::sleep_for(std::chrono::milliseconds(10));
        }
    }).detach();
}

void StopOutput() {}

}  // namespace audio
