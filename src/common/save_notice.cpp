#include "save_notice.h"

#include <algorithm>
#include <chrono>

#include "imgui.h"
#include "kernel/kernel.h"

namespace savenotice {

void Draw() {
    using clock = std::chrono::steady_clock;
    static clock::time_point until{};
    static int kind = 0;
    if (int now = kernel::g_save_problem.exchange(0)) {
        kind = now;
        until = clock::now() + std::chrono::seconds(15);
    }
    if (clock::now() >= until) return;
    ImGuiIO& io = ImGui::GetIO();
    const float s = std::clamp(io.DisplaySize.y / 900.0f, 1.0f, 4.0f);
    ImGui::SetNextWindowPos(ImVec2(io.DisplaySize.x * 0.5f, 24 * s), ImGuiCond_Always, ImVec2(0.5f, 0));
    ImGui::SetNextWindowBgAlpha(0.9f);
    if (ImGui::Begin("save notice", nullptr, ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoInputs | ImGuiWindowFlags_NoNav |
                                                 ImGuiWindowFlags_NoFocusOnAppearing | ImGuiWindowFlags_NoSavedSettings |
                                                 ImGuiWindowFlags_AlwaysAutoResize)) {
        ImGui::SetWindowFontScale(1.2f * s);
        ImGui::TextUnformatted(kind == 1 ? "Your save wasn't written: the disk is full."
                                         : "Your save wasn't written: Windows won't let the game write to its folder.");
        ImGui::SetWindowFontScale(s);
        ImGui::TextUnformatted(kind == 1 ? "Free some space on the MVP05-Plus drive, then save again."
                                         : "Check that it isn't read-only, or held by OneDrive or your antivirus, then save again.");
        ImGui::TextDisabled("Earlier copies are in the Launcher: Saves > Backups.");
    }
    ImGui::End();
}

}  // namespace savenotice
