#pragma once

#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

// Root-mount hiding for denylisted apps, ported from Zygisk-Assistant
// (https://github.com/snake-4/Zygisk-Assistant, MIT, Copyright (c) 2024 snake-4).
// See NOTICE.md. Opt-in: active when `/data/adb/vector/assistant` or `<module_dir>/assistant`
// exists.
namespace vector::assistant {

struct MountEntry {
    std::string device;
    std::string root;
    std::string mount_point;
    std::string fs_type;
    std::string source;
    std::string super_options;
};

// Parses one /proc/self/mountinfo line. Returns false on malformed input.
bool ParseMountInfoLine(std::string_view line, MountEntry &out);

// Builds a device ("major:minor") -> mount_point map from root ("/") mounts so bind mounts
// rooted on non-rootfs partitions (e.g. /data) resolve to their full absolute paths.
std::unordered_map<std::string, std::string> BuildDeviceRootMap(
    const std::vector<MountEntry> &entries);

// Resolves a mount entry's true root path using the device root map.
std::string ResolveTrueRoot(const MountEntry &entry,
                            const std::unordered_map<std::string, std::string> &device_roots);

// Pure policy: should this mount be detached to hide root/module mounts?
bool ShouldUnmount(const MountEntry &entry, std::string_view true_root);

// Convenience overload when true_root == entry.root.
inline bool ShouldUnmount(const MountEntry &entry) { return ShouldUnmount(entry, entry.root); }

// Reads /proc/self/mountinfo, then detaches every mount selected by ShouldUnmount (children
// first). Must run in a private mount namespace.
void UnmountRootMounts();

// Unshares the mount namespace (propagation made slave) and detaches root mounts.
// Returns false if the namespace could not be isolated; nothing is unmounted in that case.
bool HideRootMounts();

}  // namespace vector::assistant
