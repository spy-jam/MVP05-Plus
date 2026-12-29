// mixer output through XAudio2
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <mmreg.h>
#include <xaudio2.h>

#include <algorithm>
#include <thread>
#include <chrono>
#include <vector>
#include <atomic>

#include "audio/audio.h"
#include "audio/speakers.h"
#include "core/log.h"

namespace audio {
namespace {
std::atomic<bool> stopping{false};
std::atomic<bool> started{false};
std::atomic<bool> lost{false};  // the device went away (unplugged, its driver restarted)

struct Lost final : IXAudio2EngineCallback {
    void STDMETHODCALLTYPE OnProcessingPassStart() override {}
    void STDMETHODCALLTYPE OnProcessingPassEnd() override {}
    void STDMETHODCALLTYPE OnCriticalError(HRESULT) override { lost = true; }
} on_lost;
HANDLE finished = CreateEventW(nullptr, TRUE, FALSE, nullptr);
}

void StopOutput() {
    stopping = true;
    if (started && finished && WaitForSingleObject(finished, 1500) == WAIT_TIMEOUT)
        LOGR("audio: cleanup timed out (mixer may be blocked); process exit will reclaim resources");
}

namespace {
// Opens the output and plays until the game stops or the device is lost; back at once when there's none to open.
void Play(const std::function<void(float*, uint32_t)>& render, bool& told) {
    IXAudio2* xa = nullptr;
    IXAudio2MasteringVoice* master = nullptr;
    IXAudio2SourceVoice* voice = nullptr;
    std::vector<float> bufs;  // the submitted samples: outlives the voices
    auto cleanup = [&] {
        if (voice) { voice->Stop(); voice->DestroyVoice(); voice = nullptr; }
        if (xa) xa->StopEngine();
        if (master) { master->DestroyVoice(); master = nullptr; }
        if (xa) { xa->UnregisterForCallbacks(&on_lost); xa->Release(); xa = nullptr; }
    };
    lost = false;
    HRESULT hr = XAudio2Create(&xa, 0, XAUDIO2_DEFAULT_PROCESSOR);
    const char* stage = "XAudio2Create";
    if (SUCCEEDED(hr)) { stage = "RegisterForCallbacks"; hr = xa->RegisterForCallbacks(&on_lost); }
    if (SUCCEEDED(hr)) { stage = "CreateMasteringVoice"; hr = xa->CreateMasteringVoice(&master); }
    // surround if it's asked for and Windows' sound output has the speakers (4, 5.1, 7.1 or more), else stereo
    uint32_t channels = 2;
    std::vector<float> matrix;
    if (SUCCEEDED(hr)) {
        XAUDIO2_VOICE_DETAILS d{};
        master->GetVoiceDetails(&d);
        g_device_channels = d.InputChannels;
        matrix.resize(6 * size_t(std::max<uint32_t>(d.InputChannels, 1)));
        if (g_output == kSurround && SurroundMatrix(d.InputChannels, matrix.data())) channels = 6;
    }
    WAVEFORMATEXTENSIBLE wx{};
    WAVEFORMATEX& wf = wx.Format;
open:
    wx = {};
    wf.wFormatTag = WAVE_FORMAT_IEEE_FLOAT;
    wf.nChannels = WORD(channels);
    wf.nSamplesPerSec = kRate;
    wf.wBitsPerSample = 32;
    wf.nBlockAlign = WORD(channels * sizeof(float));
    wf.nAvgBytesPerSec = kRate * wf.nBlockAlign;
    if (channels == 6) {
        constexpr GUID kFloat = {0x00000003, 0x0000, 0x0010, {0x80, 0x00, 0x00, 0xAA, 0x00, 0x38, 0x9B, 0x71}};
        wf.wFormatTag = WAVE_FORMAT_EXTENSIBLE;
        wf.cbSize = sizeof(WAVEFORMATEXTENSIBLE) - sizeof(WAVEFORMATEX);
        wx.Samples.wValidBitsPerSample = 32;
        wx.dwChannelMask = 0x3F;  // 5.1: front left and right, centre, sub, back left and right
        wx.SubFormat = kFloat;
    }
    if (SUCCEEDED(hr)) { stage = "CreateSourceVoice"; hr = xa->CreateSourceVoice(&voice, &wf); }
    if (SUCCEEDED(hr) && channels == 6) {
        stage = "SetOutputMatrix";
        hr = voice->SetOutputMatrix(nullptr, 6, g_device_channels, matrix.data());
    }
    if (FAILED(hr) && channels == 6) {  // stereo, rather than no sound
        LOGR("audio: surround refused at %s HRESULT=%08lX, stereo instead", stage, static_cast<unsigned long>(hr));
        if (voice) voice->DestroyVoice(), voice = nullptr;
        channels = 2;
        hr = S_OK;
        goto open;
    }
    if (SUCCEEDED(hr)) { stage = "SourceVoice::Start"; hr = voice->Start(); }
    if (FAILED(hr)) {
        if (!told) LOGE("audio: %s failed HRESULT=%08lX; no sound", stage, static_cast<unsigned long>(hr));
        told = true;
        cleanup();
        return;
    }
    told = false;
    g_channels = channels;  // before the first render
    LOGR("audio: %s output started successfully (the device has %u channels)%s", channels == 6 ? "surround" : "stereo",
         g_device_channels.load(), g_output == kSurround && channels != 6 ? ", so not in surround" : "");
    constexpr uint32_t kFrames = kRate / 100, kSlots = 4;
    bufs.resize(kSlots * kFrames * channels);
    for (uint32_t n = 0; !stopping && !lost;) {
        XAUDIO2_VOICE_STATE st;
        voice->GetState(&st, XAUDIO2_VOICE_NOSAMPLESPLAYED);
        if (st.BuffersQueued >= 3) {
            Sleep(2);
            continue;
        }
        float* b = &bufs[(n % kSlots) * kFrames * channels];
        render(b, kFrames);
        if (stopping) break;
        XAUDIO2_BUFFER xb{};
        xb.AudioBytes = kFrames * wf.nBlockAlign;
        xb.pAudioData = reinterpret_cast<const BYTE*>(b);
        hr = voice->SubmitSourceBuffer(&xb);
        if (FAILED(hr)) {
            LOGE("audio: SubmitSourceBuffer failed HRESULT=%08lX", static_cast<unsigned long>(hr));
            break;
        }
        n++;  // only a submitted buffer takes a slot, XAudio2 still reads the queued ones
    }
    if (!stopping) LOGR("audio: the sound output was lost; trying again");
    cleanup();
}
}  // namespace

void StartOutput(std::function<void(float*, uint32_t)> render) {
    if (stopping || started.exchange(true)) return;
    std::thread([render] {
        const HRESULT com = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        bool told = false;  // (that there's no sound: once, not at every try)
        while (!stopping) {
            Play(render, told);
            // Guest playback clocks and completion callbacks must keep advancing even when the host has no usable audio
            // endpoint. Every few seconds the output is tried again.
            constexpr uint32_t frames = kRate / 100, kTries = 300;
            g_channels = 2;
            std::vector<float> discard(frames * 2);
            auto deadline = std::chrono::steady_clock::now();
            for (uint32_t n = 0; n < kTries && !stopping; n++) {
                deadline += std::chrono::milliseconds(10);
                std::this_thread::sleep_until(deadline);
                if (stopping) break;
                render(discard.data(), frames);
                // Do not burst through guest audio after a suspended host.
                auto now = std::chrono::steady_clock::now();
                if (now - deadline > std::chrono::milliseconds(100)) deadline = now;
            }
        }
        if (SUCCEEDED(com)) CoUninitialize();
        LOGR("audio: output thread stopped, voices and engine released");
        if (finished) SetEvent(finished);
    }).detach();
}

}  // namespace audio
