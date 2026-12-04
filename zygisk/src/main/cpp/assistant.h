#pragma once

#include <string>
#include <string_view>
#include <vector>

// Root-mount hiding for denylisted apps, ported from Zygisk-Assistant
// (https://github.com/snake-4/Zygisk-Assistant, MIT, Copyright (c) 2024 snake-4).
// See NOTICE.md. Opt-in: only active when the `assistant` file exists in the module directory.
namespace vector::assistant {

struct MountEntry {
    std::string root;
    std::string mount_point;
    std::string fs_type;
    std::string source;
};

// Parses one /proc/self/mountinfo line. Returns false on malformed input.
bool ParseMountInfoLine(std::string_view line, MountEntry &out);

// Pure policy: should this mount be detached to hide root/module mounts?
bool ShouldUnmount(const MountEntry &entry);

// Reads /proc/self/mountinfo, then detaches every mount selected by ShouldUnmount (children
// first). Must run in a private mount namespace.
void UnmountRootMounts();

// Unshares the mount namespace (propagation made slave) and detaches root mounts.
// Returns false if the namespace could not be isolated; nothing is unmounted in that case.
bool HideRootMounts();

}  // namespace vector::assistant
