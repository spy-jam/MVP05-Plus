// The draft class's files, and which dynasty is being played (draft_class.h).
#include <algorithm>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <sstream>
#include <system_error>

#include "app/app.h"
#include "core/log.h"
#include "draft_class.h"
#include "kernel/kernel.h"

namespace draftclass {
namespace {

namespace fs = std::filesystem;

std::mutex g_lock;
std::vector<std::string> g_opened;  // the save folders whose data.dat the game opened, the last one last

std::string ReadAll(const fs::path& p) {
    std::ifstream f(p, std::ios::binary);
    std::ostringstream s;
    s << f.rdbuf();
    return s.str();
}

fs::path File(const std::string& dynasty, bool used) {
    return app::ExeDir() / "draft class" / (dynasty + (used ? "-used.txt" : ".txt"));
}

}  // namespace

void Watch() {
    kernel::SetOpenNotice([](const std::string& path) {
        // (U:\3243E3843952\data.dat: read when a save is loaded, written when it's saved)
        constexpr std::string_view kFile = "\\data.dat";
        if (path.size() <= kFile.size() || path.compare(path.size() - kFile.size(), kFile.size(), kFile) != 0) return;
        std::string folder = path.substr(0, path.size() - kFile.size());
        folder = folder.substr(folder.find_last_of("\\:") + 1);
        if (folder.size() != 12 || folder.find_first_not_of("0123456789ABCDEF") != std::string::npos) return;
        std::lock_guard<std::mutex> lock(g_lock);
        std::erase(g_opened, folder);
        g_opened.push_back(folder);
    });
}

std::string CurrentDynasty() {
    std::vector<std::string> all;
    {
        std::lock_guard<std::mutex> lock(g_lock);
        all = g_opened;
    }
    for (auto it = all.rbegin(); it != all.rend(); ++it) {
        // its name and kind, in 16-bit letters: "Name=KCR (Dynasty)"
        std::string meta = ReadAll(kernel::ResolvePath("U:\\" + *it + "\\SaveMeta.xbx", 0)), text;
        std::copy_if(meta.begin(), meta.end(), std::back_inserter(text), [](char c) { return c != 0; });
        if (text.find("(Dynasty)") != std::string::npos || text.find("(Owner") != std::string::npos) return *it;
    }
    return "";
}

std::string Load(const std::string& dynasty, bool used) {
    std::error_code ec;
    fs::path p = File(dynasty, used);
    return !dynasty.empty() && fs::is_regular_file(p, ec) ? ReadAll(p) : "";
}

bool Save(const std::string& dynasty, const std::vector<Used>& all) {
    fs::path p = File(dynasty, true), part = p;
    part += ".part";
    {
        std::ofstream f(part, std::ios::binary);
        f << WriteUsed(all);
        if (!f.good()) return false;
    }
    std::error_code ec;
    fs::rename(part, p, ec);
    return !ec;
}

}  // namespace draftclass
