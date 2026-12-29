#include "save_backup.h"

#include <algorithm>
#include <chrono>
#include <cstring>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>
#include <system_error>
#include <vector>

#include "app/app.h"
#include "core/log.h"
#include "kernel/crypto.h"

namespace fs = std::filesystem;

namespace saves {

namespace {

std::string Text(const fs::path& p) {  // for the log, on every platform
    auto u8 = p.u8string();
    return std::string(u8.begin(), u8.end());
}

// (the first line of a season's last day: the Launcher takes it for one of its own copies of one save)
constexpr const char* kSeason = "one save, backed up by MVP05-Plus Launcher: last day of the season";
constexpr const char* kList = "backup-contents.txt";  // in each backup: what it holds, and the mark of ours

// every file under the drive with its size and time, sorted: two drives with the same list hold the same saves
std::string Contents(const fs::path& drive) {
    std::vector<std::string> lines;
    std::error_code ec;
    for (fs::recursive_directory_iterator it(drive, fs::directory_options::skip_permission_denied, ec), end;
         !ec && it != end; it.increment(ec)) {
        if (!it->is_regular_file(ec)) continue;
        auto rel = fs::relative(it->path(), drive, ec).generic_u8string();
        auto size = it->file_size(ec);
        auto time = it->last_write_time(ec).time_since_epoch().count();
        std::ostringstream line;
        line << std::string(rel.begin(), rel.end()) << '\t' << size << '\t' << time;
        lines.push_back(line.str());
    }
    std::sort(lines.begin(), lines.end());
    std::string out;
    for (auto& l : lines) out += l + '\n';
    return out;
}

std::string ReadAll(const fs::path& p) {
    std::ifstream f(p, std::ios::binary);
    std::ostringstream s;
    s << f.rdbuf();
    return s.str();
}

// the backups made for this hard disk, oldest first: by when each was completed (its list is written last)
std::vector<fs::path> Ours(const fs::path& root, const std::wstring& prefix) {
    std::vector<std::pair<fs::file_time_type, fs::path>> found;
    std::error_code ec;
    for (fs::directory_iterator it(root, ec), end; !ec && it != end; it.increment(ec)) {
        if (!it->is_directory(ec)) continue;
        std::wstring name = it->path().filename().wstring();
        if (name.rfind(prefix, 0) != 0 || !fs::is_regular_file(it->path() / kList, ec)) continue;
        // hdd's backups are named by date alone, hdd2's "hdd2 <date>": a date starts with a digit
        if (prefix.empty() && (name.empty() || name[0] < L'0' || name[0] > L'9')) continue;
        found.emplace_back(fs::last_write_time(it->path() / kList, ec), it->path());
    }
    std::sort(found.begin(), found.end());
    std::vector<fs::path> out;
    for (auto& f : found) out.push_back(f.second);
    return out;
}

std::wstring Stamp() {
    std::time_t t = std::time(nullptr);
    std::tm tm{};
#ifdef _WIN32
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    wchar_t buf[32];
    wcsftime(buf, 32, L"%Y-%m-%d %H-%M-%S", &tm);
    return buf;
}

}  // namespace

void Backup() {
    if (!g_keep) {
        LOGI("save backups: off (save_backups = 0)");
        return;
    }
    try {
        // the same hard disk folder main.cpp gives the game: hdd, or hdd2... for a second copy on this PC
        std::wstring hdd = app::Instance() > 1 ? L"hdd" + std::to_wstring(app::Instance()) : L"hdd";
        fs::path drive = app::ExeDir() / hdd / L"E";
        fs::path root = app::ExeDir() / L"save backups";
        std::wstring prefix = app::Instance() > 1 ? hdd + L" " : L"";
        std::error_code ec;
        if (!fs::is_directory(drive, ec) || fs::is_empty(drive, ec)) {
            LOGI("save backups: no saves yet");
            return;
        }
        std::string contents = Contents(drive);
        auto backups = Ours(root, prefix);
        if (!backups.empty() && ReadAll(backups.back() / kList) == contents) {
            LOGI("save backups: saves unchanged since %s", Text(backups.back().filename()).c_str());
        } else {
            fs::path dst = root / (prefix + Stamp());
            for (int n = 2; fs::exists(dst, ec); n++) dst = root / (prefix + Stamp() + L" (" + std::to_wstring(n) + L")");
            fs::create_directories(dst, ec);
            fs::copy(drive, dst / L"E", fs::copy_options::recursive, ec);
            if (ec) {
                LOGE("save backups: copying to %s failed: %s", Text(dst).c_str(), ec.message().c_str());
                fs::remove_all(dst, ec);  // a partial copy is no backup; without the list it would never be pruned
                return;
            }
            std::ofstream(dst / kList, std::ios::binary) << contents;  // written last: only a complete copy is ours
            LOGR("save backups: saves copied to %s", Text(dst).c_str());
            backups.push_back(dst);
        }
        // the newest g_keep of each: the game's copies of every save, and the Launcher's of one save before it changed
        // it ("one save, backed up by ..." starts their list), which an evening in the Save Editor makes dozens of
        std::vector<fs::path> all, single, seasons;
        for (auto& b : backups) {
            std::ifstream f(b / kList, std::ios::binary);
            std::string first;
            std::getline(f, first);
            (first.rfind(kSeason, 0) == 0 ? seasons : first.rfind("one save, backed up by", 0) == 0 ? single : all).push_back(b);
        }
        for (auto* kind : {&all, &single, &seasons})
            for (size_t i = 0; i + g_keep < kind->size(); i++) {
                fs::remove_all((*kind)[i], ec);
                LOGI("save backups: removed the oldest, %s", Text((*kind)[i].filename()).c_str());
            }
    } catch (const std::exception& e) {
        LOGE("save backups: %s", e.what());
    }
}

void Sign(const uint8_t* data, size_t size, uint8_t signature[20]) {
    const uint8_t key[16] = {};  // (this PC's hard disk key)
    crypto::Hmac(key, sizeof key, data, size, nullptr, 0, signature);
}

bool KeepSeason(const uint8_t* payload, size_t size, const uint8_t signature[20]) {
    constexpr size_t kHeader = 0x50, kPayload = 0x108;  // two signatures and room, the header they sign, the payload
    if (!g_keep) return false;
    try {
        const std::wstring hdd = app::Instance() > 1 ? L"hdd" + std::to_wstring(app::Instance()) : L"hdd";
        const fs::path saves = app::ExeDir() / hdd / L"E" / L"UDATA" / L"45410056";
        std::error_code ec;
        bool kept = false;
        for (fs::directory_iterator it(saves, ec), end; !ec && it != end; it.increment(ec)) {
            std::ifstream f(it->path() / "data.dat", std::ios::binary);
            std::vector<uint8_t> head(kPayload);
            if (!f || !f.read(reinterpret_cast<char*>(head.data()), std::streamsize(head.size()))) continue;
            if (std::memcmp(head.data() + 0x14, signature, 20) != 0) continue;
            uint32_t long_ = 0;
            std::memcpy(&long_, head.data() + kHeader + 4, 4);
            if (long_ != size) continue;
            const std::wstring prefix = app::Instance() > 1 ? hdd + L" " : L"";
            const std::wstring name = prefix + Stamp() + L" last day of the season";
            const fs::path root = app::ExeDir() / L"save backups";
            fs::path dst = root / name;
            for (int n = 2; fs::exists(dst, ec); n++) dst = root / (name + L" (" + std::to_wstring(n) + L")");
            const fs::path folder = dst / L"E" / L"UDATA" / L"45410056" / it->path().filename();
            fs::create_directories(folder, ec);
            for (const char* small : {"SaveMeta.xbx", "saveimage.xbx"})
                fs::copy_file(it->path() / small, folder / small, ec);
            ec.clear();
            Sign(payload, size, head.data() + 0x14);
            bool ok;
            {
                std::ofstream o(folder / "data.dat", std::ios::binary);
                o.write(reinterpret_cast<const char*>(head.data()), std::streamsize(head.size()));
                o.write(reinterpret_cast<const char*>(payload), std::streamsize(size));
                o.flush();
                ok = bool(o);
            }
            if (ok) {
                std::ofstream list(dst / kList, std::ios::binary);
                list << kSeason << "\n";
                ok = bool(list.flush());
            }
            if (!ok) {
                LOGE("season's last day: %s couldn't be written", Text(dst).c_str());
                fs::remove_all(dst, ec);
                continue;
            }
            LOGR("season's last day: kept for League News in %s", Text(dst.filename()).c_str());
            kept = true;
        }
        return kept;
    } catch (const std::exception& e) {
        LOGE("season's last day: %s", e.what());
        return false;
    }
}

}  // namespace saves
