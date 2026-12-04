#include "assistant.h"

#include <cerrno>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <sched.h>
#include <sys/mount.h>

// Logging is optional so the pure parsing/policy code can be host-tested.
#ifdef VECTOR_ASSISTANT_HOST_TEST
#define ASSIST_LOGW(...) ((void)0)
#define ASSIST_LOGD(...) ((void)0)
#else
#include <common/logging.h>
#define ASSIST_LOGW(...) LOGW(__VA_ARGS__)
#define ASSIST_LOGD(...) LOGD(__VA_ARGS__)
#endif

namespace vector::assistant {
namespace {

constexpr std::string_view kMountDirs[] = {"/data/adb", "/debug_ramdisk"};
constexpr std::string_view kFsNames[] = {"KSU", "APatch", "magisk", "worker"};

// mountinfo escapes space/tab/newline/backslash as \040 \011 \012 \134.
std::string Unescape(std::string_view in) {
    std::string out;
    out.reserve(in.size());
    for (size_t i = 0; i < in.size(); ++i) {
        if (in[i] == '\\' && i + 3 < in.size() && in[i + 1] >= '0' && in[i + 1] <= '7' &&
            in[i + 2] >= '0' && in[i + 2] <= '7' && in[i + 3] >= '0' && in[i + 3] <= '7') {
            out.push_back(static_cast<char>(((in[i + 1] - '0') << 6) | ((in[i + 2] - '0') << 3) |
                                            (in[i + 3] - '0')));
            i += 3;
        } else {
            out.push_back(in[i]);
        }
    }
    return out;
}

bool PathMatchesDir(std::string_view path, std::string_view dir) {
    if (path.size() < dir.size() || path.substr(0, dir.size()) != dir) return false;
    return path.size() == dir.size() || path[dir.size()] == '/';
}

bool MatchesAnyMountDir(std::string_view path) {
    for (auto dir : kMountDirs) {
        if (PathMatchesDir(path, dir)) return true;
    }
    return false;
}

// Checks whether an overlay super_options string references any hidden mount directory
// in lowerdir (colon-separated), upperdir, or workdir.
bool OverlayUsesHiddenDir(std::string_view super_opts) {
    size_t pos = 0;
    while (pos < super_opts.size()) {
        size_t comma = super_opts.find(',', pos);
        if (comma == std::string_view::npos) comma = super_opts.size();
        std::string_view opt = super_opts.substr(pos, comma - pos);
        pos = comma + 1;

        size_t eq = opt.find('=');
        if (eq == std::string_view::npos) continue;
        std::string_view key = opt.substr(0, eq);
        std::string_view val = opt.substr(eq + 1);

        if (key == "upperdir" || key == "workdir") {
            if (MatchesAnyMountDir(val)) return true;
        } else if (key == "lowerdir") {
            size_t seg_pos = 0;
            while (seg_pos < val.size()) {
                size_t colon = val.find(':', seg_pos);
                if (colon == std::string_view::npos) colon = val.size();
                if (MatchesAnyMountDir(val.substr(seg_pos, colon - seg_pos))) return true;
                seg_pos = colon + 1;
            }
        }
    }
    return false;
}

}  // namespace

bool ParseMountInfoLine(std::string_view line, MountEntry &out) {
    std::vector<std::string_view> tok;
    size_t pos = 0;
    while (pos < line.size()) {
        while (pos < line.size() && line[pos] == ' ') ++pos;
        size_t end = line.find(' ', pos);
        if (end == std::string_view::npos) end = line.size();
        if (end > pos) tok.push_back(line.substr(pos, end - pos));
        pos = end;
    }
    // id parent maj:min root mount_point opts [optional...] - fs_type source super_opts
    if (tok.size() < 10) return false;
    size_t sep = 6;
    while (sep < tok.size() && tok[sep] != "-") ++sep;
    if (sep + 3 >= tok.size()) return false;
    out.device = std::string(tok[2]);
    out.root = Unescape(tok[3]);
    out.mount_point = Unescape(tok[4]);
    out.fs_type = std::string(tok[sep + 1]);
    out.source = Unescape(tok[sep + 2]);
    out.super_options = Unescape(tok[sep + 3]);
    return true;
}

std::unordered_map<std::string, std::string> BuildDeviceRootMap(
    const std::vector<MountEntry> &entries) {
    std::unordered_map<std::string, std::string> map;
    for (const auto &entry : entries) {
        if (entry.root == "/") {
            map[entry.device] = entry.mount_point;
        }
    }
    return map;
}

std::string ResolveTrueRoot(const MountEntry &entry,
                            const std::unordered_map<std::string, std::string> &device_roots) {
    auto it = device_roots.find(entry.device);
    if (it != device_roots.end() && it->second != "/") {
        if (entry.root == "/") return it->second;
        return it->second + entry.root;
    }
    return entry.root;
}

bool ShouldUnmount(const MountEntry &entry, std::string_view true_root) {
    if (MatchesAnyMountDir(true_root) || MatchesAnyMountDir(entry.mount_point)) return true;
    if (entry.fs_type == "overlay" && OverlayUsesHiddenDir(entry.super_options)) return true;
    if (entry.fs_type == "overlay" || entry.fs_type == "tmpfs") {
        for (auto name : kFsNames) {
            if (entry.source == name) return true;
        }
    }
    return false;
}

void UnmountRootMounts() {
    std::ifstream f("/proc/self/mountinfo");
    std::vector<MountEntry> entries;
    std::string line;
    while (std::getline(f, line)) {
        MountEntry e;
        if (ParseMountInfoLine(line, e)) entries.push_back(std::move(e));
    }
    const auto device_roots = BuildDeviceRootMap(entries);
    for (auto it = entries.rbegin(); it != entries.rend(); ++it) {
        const auto true_root = ResolveTrueRoot(*it, device_roots);
        if (!ShouldUnmount(*it, true_root)) continue;
        if (umount2(it->mount_point.c_str(), MNT_DETACH) == 0) {
            ASSIST_LOGD("assistant: detached {}", it->mount_point);
        } else {
            ASSIST_LOGW("assistant: umount2({}) failed: {}", it->mount_point, strerror(errno));
        }
    }
}

bool HideRootMounts() {
    if (unshare(CLONE_NEWNS) != 0) {
        ASSIST_LOGW("assistant: unshare(CLONE_NEWNS) failed: {}", strerror(errno));
        return false;
    }
    // Stop our unmounts from propagating back to the zygote/global namespace.
    if (mount("rootfs", "/", nullptr, MS_SLAVE | MS_REC, nullptr) != 0) {
        ASSIST_LOGW("assistant: making / rslave failed: {}", strerror(errno));
        return false;
    }
    UnmountRootMounts();
    return true;
}

}  // namespace vector::assistant
